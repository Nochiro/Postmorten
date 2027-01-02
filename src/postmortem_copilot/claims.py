"""Versioned bounded extraction; model inventories are annotations, never authority."""
from dataclasses import dataclass,asdict
import hashlib
import re
from ._pipeline.claim_verifier import IDS,normalize,claim_type

CLAIM_SCHEMA='2.0'
MAX_CLAIMS=256
MAX_TEXT=65536
MAX_ATOM=4096
PREDICATE=re.compile(r'\b(?:was|were|is|are|returned|recorded|had|has|observed|occurred|started|recovered|caused|failed|restarted|succeeded|lasted|received|stopped|increased|decreased)\b',re.I)

@dataclass
class AtomicClaim:
    text:str
    section:str
    origin:str
    line:int
    referenced_ids:list
    claim_type:str
    context:str=''
    original_text:str=''
    source_start:int=0
    source_end:int=0
    parent_id:str=''
    claim_id:str=''
    qualifiers:tuple=()

    def metadata(self):
        return dict(schema_version=CLAIM_SCHEMA,claim_id=self.claim_id,parent_id=self.parent_id,
            original_text=self.original_text,source=dict(field=self.origin,section=self.section,line=self.line,start=self.source_start,end=self.source_end),
            qualifiers=list(self.qualifiers),uncertainty=any(q in self.qualifiers for q in ('may','might','unknown','unresolved','approximately','about')))


def identifier(*parts):return 'C'+hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def extract(state,include_analysis=True,*,skip_markup=False):
    claims=[];limitations=[];omitted_inventory=[];seen_material=0;section='Preamble';fields=[];processed=0
    draft=state.get('draft','')
    if not isinstance(draft,str):draft='';limitations.append('invalid_draft_type')
    if len(draft)>MAX_TEXT:limitations.append('draft_character_limit');draft=draft[:MAX_TEXT]
    # Paragraph/row citations are local. Keep absolute character offsets in each field.
    offset=0;block=[];block_start=0;block_line=1
    def flush():
        nonlocal block
        if block:fields.append(('draft',section,block_line,block_start,''.join(block).rstrip('\r\n'),()))
        block=[]
    for line_no,line in enumerate(draft.splitlines(keepends=True),1):
        clean=line.rstrip('\r\n');heading=re.match(r'^#{1,6}\s+(.+)$',clean)
        if heading:flush();section=heading[1].strip()
        elif skip_markup and re.fullmatch(r'\s*(?:[-*_]\s*){3,}',clean):flush()
        elif not clean.strip():flush()
        elif clean.lstrip().startswith('|') or re.match(r'^\s*(?:[-*]|\d+\.)\s+',clean):
            flush()
            if clean.lstrip().startswith('|') and (re.fullmatch(r'[|:\-\s]+',clean) or clean.strip('| ').lower().startswith(('event |','observation |','factor |'))):pass
            else:fields.append(('draft',section,line_no,offset,clean,()))
        else:
            if not block:block_start=offset;block_line=line_no
            block.append(line)
        offset+=len(line)
    flush()
    if include_analysis:
        for key,entries in (('correlated_findings',state.get('correlated_findings',[])),('hypotheses',state.get('hypotheses',[])),('agent_hypotheses',state.get('agent_hypotheses',[]))):
            if not isinstance(entries,list):limitations.append('invalid_analysis_field');continue
            for index,item in enumerate(entries[:MAX_CLAIMS+1]):
                if not isinstance(item,dict):continue
                for field in ('description','root_cause','explanation','claims'):
                    value=item.get(field)
                    values=value if field=='claims' and isinstance(value,list) else [value]
                    for j,text in enumerate(values[:16]):
                        if isinstance(text,str) and text:fields.append((f'{key}[{index}].{field}'+(f'[{j}]' if field=='claims' else ''),'Hypotheses' if 'hypotheses' in key else 'Correlated Findings',0,0,text,tuple(item.get('evidence_ids',item.get('supporting',[])))))
            if len(entries)>MAX_CLAIMS:limitations.append('analysis_entry_limit')
    for origin,sec,line,base,body,inherited in fields:
        processed+=len(body)
        if processed>MAX_TEXT*2:limitations.append('extraction_character_limit');break
        refs=list(dict.fromkeys(IDS.findall(body) or inherited));parent=identifier(origin,base,body)
        # No decimal/ISO timestamp split. Quotes are retained as an indivisible observation.
        spans=[];start=0;causal_link=False
        for match in re.finditer(r'(?<=[.!?])\s+(?=[A-Z*`])|;\s+|\s+(?:and|but|whereas|while|because)\s+',body):
            prefix=body[:match.start()]
            if prefix.count('"')%2 or prefix.count('“')!=prefix.count('”'):continue
            rest=body[match.end():]
            if match[0].strip()=='and' and body.lower().startswith('duration between observation'):continue
            if match[0].strip() in ('and','but','whereas','while','because') and not PREDICATE.search(rest):continue
            if match[0].strip()=='because':causal_link=True
            spans.append((start,match.start()));start=match.end()
        spans.append((start,len(body)))
        if causal_link and not re.match(r'^\s*(?:Collect|Review|Consider|Investigate|Capture|Restart|Tune|Add|Measure)\b',body,re.I):
            # True components do not establish the asserted causal relationship.
            spans.append((0,len(body)))
        for begin,end in spans:
            text=body[begin:end].strip();left=begin+len(body[begin:end])-len(body[begin:end].lstrip())
            if not text or skip_markup and re.fullmatch(r'\d+[.)]',text):continue
            seen_material+=1
            if len(claims)>=MAX_CLAIMS:limitations.append('claim_limit');continue
            if len(text)>MAX_ATOM:limitations.append('atomic_character_limit');text=text[:MAX_ATOM]
            local=list(dict.fromkeys(IDS.findall(text) or refs))
            source_text=text
            if begin and re.match(r'^(?:recorded|returned|observed|was|had|has)\b',text,re.I):
                subject=next((s for s in state.get('affected_services',[]) if re.search(r'(?<![\w.-])'+re.escape(s)+r'(?![\w.-])',body[:begin])),None)
                if subject:text=subject+' '+text
            quals=tuple(q for q in ('observed','recorded','sampled','exactly','approximately','about','may','might','unknown','unresolved') if re.search(r'\b'+q+r'\b',text,re.I))
            c=AtomicClaim(text,sec,origin,line,local,claim_type(text,sec),body,body,base+left,base+end,parent,identifier(origin,base+left,text),quals)
            claims.append(c)
    inventory=state.get('structured_claims')
    if inventory is not None:
        if not isinstance(inventory,list):limitations.append('invalid_structured_inventory');inventory=[]
        inventory_text={normalize(v.get('text','')).strip().casefold() for v in inventory[:MAX_CLAIMS] if isinstance(v,dict) and isinstance(v.get('text'),str)}
        omitted_inventory=[c.claim_id for c in claims if normalize(c.text).strip().casefold() not in inventory_text and normalize(c.original_text).strip().casefold() not in inventory_text]
        if len(inventory)>MAX_CLAIMS:limitations.append('inventory_limit')
    coverage=dict(schema_version=CLAIM_SCHEMA,evaluated=len(claims),material_candidates=seen_material,
        omitted=max(0,seen_material-len(claims)),truncated=bool(limitations),extraction_complete=not limitations,
        limitations=sorted(set(limitations)),omitted_from_model_inventory=omitted_inventory,
        inventory_authoritative=False,unrecognized=0)
    return claims,coverage
