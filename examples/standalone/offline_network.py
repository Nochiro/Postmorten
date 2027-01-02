"""Offline-example audit policy, not a sandbox for untrusted Python code.

Only stdlib socketpair's private, ephemeral loopback connection is permitted.
Ordinary loopback/external connections, DNS, binds and datagrams remain forbidden.
"""
import socket
import sys


class OfflineNetwork:
    def __init__(self):
        self.pair_codes=frozenset(function.__code__ for function in
            (getattr(socket,'_fallback_socketpair',None),socket.socketpair)
            if hasattr(function,'__code__'))

    def private_pair(self,event,args):
        if event not in ('socket.bind','socket.connect','socket.connect_ex') or len(args)!=2:
            return False
        sock,address=args
        if (sock.family not in (socket.AF_INET,socket.AF_INET6) or sock.type!=socket.SOCK_STREAM
                or not isinstance(address,tuple) or len(address) not in (2,4)
                or address[0] not in ('127.0.0.1','::1')):
            return False
        frame=sys._getframe(1)
        for _ in range(8):
            if frame is None:break
            if frame.f_code in self.pair_codes:
                listener=frame.f_locals.get('lsock')
                if event=='socket.bind':
                    return sock is listener and address[1]==0
                return (sock is frame.f_locals.get('csock') and listener is not None
                        and address[:2]==listener.getsockname()[:2])
            frame=frame.f_back
        return False

    def __call__(self,event,args):
        if event in ('socket.connect','socket.connect_ex','socket.bind','socket.sendto','socket.sendmsg',
                     'socket.getaddrinfo','socket.gethostbyname','socket.gethostbyaddr','socket.getnameinfo'):
            if self.private_pair(event,args):return
            raise PermissionError('network is forbidden in this simulated example')


def install():
    policy=OfflineNetwork();sys.addaudithook(policy);return policy
