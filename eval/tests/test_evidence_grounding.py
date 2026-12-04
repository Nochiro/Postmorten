"""Deterministic checks of selection, metric semantics and citation provenance."""
import unittest
from backend.app.agent.evidence import catalog, check_draft, check_ids, counter_summary, render_evidence, select_logs


class GroundingTests(unittest.TestCase):
    def state(self):
        return {'logs':{'cart-svc':{'logs':[{'timestamp':100,'level':'INFO','message':'real'}]}},
                'metrics':{'cart-svc':{'up':{'series':[{'labels':{'job':'cart-svc'},'datapoints':[[0,'1'],[5,'0'],[10,'1']]}]}}}}

    def test_late_errors_and_recovery_survive_selection(self):
        rows=[{'timestamp':i,'level':'ERROR' if 45<=i<55 else 'INFO','message':str(i)} for i in range(100)]
        selected=select_logs(rows)
        self.assertLessEqual(len(selected),24)
        self.assertIn(rows[0],selected)
        self.assertIn(rows[-1],selected)
        self.assertIn(rows[45],selected)
        self.assertIn(rows[54],selected)
        self.assertTrue(any(r['timestamp']>54 for r in selected))

    def test_counter_resets_and_partial_windows_are_explicit(self):
        summary=counter_summary([[0,'10'],[5,'14'],[10,'2'],[15,'5']])
        self.assertEqual(summary['observed_reset_aware_increase'],9)
        self.assertEqual(summary['observed_resets'],1)
        self.assertIn('Not an exact incident request count',summary['interpretation'])

    def test_matching_histogram_deltas_produce_sampled_mean(self):
        labels={'endpoint':'home','job':'frontend-svc'}
        state={'metrics':{'frontend-svc':{
            'request_duration_seconds_sum':{'series':[{'labels':labels,'datapoints':[[0,'0'],[5,'2'],[10,'8']]}]},
            'request_duration_seconds_count':{'series':[{'labels':labels,'datapoints':[[0,'0'],[5,'1'],[10,'3']]}]}}}}
        derived=next(v for v in catalog(state).values() if v['kind']=='sampled_latency')
        self.assertAlmostEqual(derived['covered_mean_seconds'],8/3)
        self.assertEqual(derived['maximum_interval_mean'],[5,10,3])

    def test_source_errors_and_stderr_visibility_are_not_silenced(self):
        state=self.state()
        state['metrics']['cart-svc']['requests_total']={'error':'unavailable'}
        text=render_evidence(state)
        self.assertIn('unavailable',text)
        self.assertIn('stderr',text)
        self.assertIn('not business success',text)
        self.assertIn('not historical',text)

    def test_ids_are_stable_and_fabricated_citations_fail(self):
        state=self.state()
        ids=list(catalog(state))
        self.assertEqual(ids,list(catalog(state)))
        check_ids(ids[:1],state)
        with self.assertRaises(ValueError):
            check_ids(['E000000000000'],state)
        with self.assertRaises(ValueError):
            check_ids([],state)
        body='\n'.join('## '+s for s in ['Summary','Timeline','Impact','Root Cause','Contributing Factors','Remediation Suggestions'])
        check_draft(body+'\n['+ids[0]+']',state)
        with self.assertRaises(ValueError):
            check_draft(body+'\n[E000000000000]',state)

class PipelineFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_error_is_not_a_successful_finding(self):
        from unittest.mock import AsyncMock, Mock, patch
        from backend.app.agent import nodes
        structured=Mock()
        structured.ainvoke=AsyncMock(side_effect=RuntimeError('provider failure'))
        model=Mock()
        model.with_structured_output.return_value=structured
        with patch.object(nodes,'_model',return_value=model):
            with self.assertRaisesRegex(RuntimeError,'Correlation failed'):
                await nodes.correlate({'logs':{},'metrics':{}})

    async def test_fake_model_citation_fails_and_pending_is_not_approved(self):
        from unittest.mock import AsyncMock, Mock, patch
        from types import SimpleNamespace
        from backend.app.agent import nodes
        model=Mock()
        model.with_structured_output.return_value.ainvoke=AsyncMock(
            return_value=SimpleNamespace(findings=[SimpleNamespace(evidence_ids=['E000000000000'])]))
        with patch.object(nodes,'_model',return_value=model):
            with self.assertRaisesRegex(RuntimeError,'Unknown evidence IDs'):
                await nodes.correlate({'logs':{},'metrics':{}})
        self.assertEqual(nodes.review({'review_status':'pending'})['review_status'],'blocked')

    async def test_api_marks_graph_failure_failed(self):
        from unittest.mock import AsyncMock, patch
        from backend.app.api import incidents
        with patch.object(incidents.graph,'ainvoke',new=AsyncMock(side_effect=RuntimeError('bad evidence'))):
            await incidents._run_incident_graph('offline-failure',{})
        result=incidents.INCIDENTS.pop('offline-failure')
        self.assertEqual(result['status'],'failed')
        self.assertIn('bad evidence',result['result']['error'])

    async def test_rate_limit_retry_is_bounded(self):
        import httpx
        from groq import RateLimitError
        from unittest.mock import AsyncMock, patch
        from backend.app.agent import nodes
        response=httpx.Response(429,request=httpx.Request('POST','https://api.groq.com/openai/v1/chat/completions'))
        error=RateLimitError('Please try again in 0.01s',response=response,body={})
        model=AsyncMock()
        model.ainvoke.side_effect=error
        with patch.object(nodes.asyncio,'sleep',new=AsyncMock()) as sleep:
            with self.assertRaises(RateLimitError):
                await nodes._invoke(model,'prompt')
        self.assertEqual(model.ainvoke.await_count,3)
        self.assertEqual(sleep.await_count,2)


class PromptCoverageTests(unittest.TestCase):
    def test_error_after_healthy_prefix_and_all_series_visible(self):
        from backend.app.agent.prompts import build_correlate_prompt
        state={'logs':{'frontend-svc':{'logs':[
            {'timestamp':i,'level':'INFO' if i<50 else 'ERROR','message':'healthy' if i<50 else 'actual late failure'} for i in range(60)]}},
            'metrics':{'frontend-svc':{'requests_total':{'series':[
                {'labels':{'endpoint':str(i),'http_status':'502' if i==6 else '200'},'datapoints':[[0,'1'],[5,'2']]} for i in range(7)]}}}}
        prompt=build_correlate_prompt(state)
        self.assertIn('actual late failure',prompt)
        self.assertIn('"http_status":"502"',prompt)
        self.assertIn('unknown initiator',prompt)

    def test_subsecond_timestamp_parsing(self):
        from backend.app.mcp_server.tools_logs import _parse_iso8601_timestamp
        from backend.app.mcp_server.tools_metrics import _parse_iso8601_timestamp as metric_parse
        for parse in [_parse_iso8601_timestamp,metric_parse]:
            self.assertAlmostEqual(parse('1970-01-01T00:00:01.250000Z'),1.25)

class PromptBudgetTests(unittest.TestCase):
    def test_source_quotes_are_not_duplicated_into_each_stage(self):
        from backend.app.agent.prompts import build_draft_prompt
        marker='a canonical quotation copied from the evidence catalog'
        state={'correlated_findings':[{'description':'observed failure','evidence_ids':['E123456789abc'],
                                     'supporting_evidence':[marker*100]}]}
        text=build_draft_prompt(state)
        self.assertNotIn(marker,text)
        self.assertIn('observed failure',text)
        self.assertIn('E123456789abc',text)

class NativeSchemaTests(unittest.TestCase):
    def test_strict_schema_requires_every_nested_property(self):
        from langchain_groq import ChatGroq
        from backend.app.agent.prompts import CorrelationOutput,HypothesisOutput,PostmortemDraft
        convert=ChatGroq.with_structured_output.__globals__['convert_to_json_schema']
        def check(value):
            if isinstance(value,dict):
                if 'properties' in value:
                    self.assertEqual(set(value.get('required',[])),set(value['properties']))
                    self.assertIs(value.get('additionalProperties'),False)
                for item in value.values():
                    check(item)
            elif isinstance(value,list):
                for item in value:
                    check(item)
        for model in [CorrelationOutput,HypothesisOutput,PostmortemDraft]:
            check(convert(model,strict=True))

    def test_configured_gpt_oss_uses_native_schema(self):
        from unittest.mock import Mock,patch
        from backend.app.agent.nodes import _structured
        from backend.app.agent.prompts import PostmortemDraft
        model=Mock()
        with patch.dict('os.environ',{'GROQ_MODEL':'openai/gpt-oss-120b'}):
            _structured(model,PostmortemDraft)
        model.with_structured_output.assert_called_once_with(PostmortemDraft,method='json_schema',strict=True)

    def test_recovery_adjacent_to_largest_gap_is_selected(self):
        rows=[{'timestamp':i,'level':'INFO','message':'served'} for i in range(40)]
        rows += [{'timestamp':100+i,'level':'INFO','message':'served'} for i in range(40)]
        selected=select_logs(rows,8)
        self.assertIn(rows[39],selected)
        self.assertIn(rows[40],selected)

class MetricCollectionTests(unittest.TestCase):
    def test_render_distinguishes_empty_stderr_and_counter_increase(self):
        state={'runtime_evidence':{'frontend-svc':{'stderr_read_status':'ok','stderr_fallback_records_retrieved':0}},
               'logs':{'frontend-svc':{'logs':[]}},
               'metrics':{'frontend-svc':{'requests_total':{'series':[{'labels':{'endpoint':'home','http_status':'502'},
                          'datapoints':[[0,'6'],[5,'13']]}]}}}}
        text=render_evidence(state)
        self.assertIn('queried successfully: 0 fallback records',text)
        self.assertIn('6 -> 13; sampled increase 7',text)
        self.assertIn('business_route_failure_observed',text)
        self.assertIn('GET /',text)

    def test_availability_query_step_and_scrape_metadata_match_configuration(self):
        from pathlib import Path
        from unittest.mock import Mock,patch
        import yaml
        from backend.app.mcp_server.tools_metrics import query_metrics
        config=yaml.safe_load((Path(__file__).resolve().parents[2]/'infra/prometheus/prometheus.yml').read_text())
        metadata=next(v for v in catalog({}).values() if v['kind']=='metric_collection')
        self.assertEqual(config['global']['scrape_interval'],str(metadata['scrape_interval_seconds'])+'s')
        response=Mock()
        response.json.return_value={'status':'success','data':{'result':[]}}
        with patch('backend.app.mcp_server.tools_metrics.requests.get',return_value=response) as request:
            query_metrics('cart-svc','up','2026-11-14T20:24:24Z','2026-11-14T20:25:59Z')
        self.assertEqual(request.call_args.kwargs['params']['step'],'5s')


if __name__=='__main__':
    unittest.main(verbosity=2)
