"""Join only two verified lab WAN switches; never create a host-side interface."""
import json
import subprocess
from driver import request


def connect(first,second):
    def process(work):
        data=request(work,{'action':'ping'})
        if 'pid' not in data:
            # Older controllers expose no pid; locate this exact owned server and verify its netns.
            listing=subprocess.check_output(['ps','-eo','pid,args'],text=True)
            suffix='driver.py serve --workdir '+str(work)
            matches=[int(line.strip().split()[0]) for line in listing.splitlines() if line.strip().endswith(suffix)]
            if len(matches)!=1: raise RuntimeError('cannot identify the existing lab controller')
            data['pid']=matches[0]
            data['namespace']=subprocess.check_output(['sudo','-n','readlink',f'/proc/{data["pid"]}/ns/net'],text=True).strip()
        actual=subprocess.check_output(['sudo','-n','readlink',f'/proc/{data["pid"]}/ns/net'],text=True).strip()
        if actual!=data['namespace']: raise RuntimeError('lab namespace changed')
        links=json.loads(subprocess.check_output(['sudo','-n','nsenter','-t',str(data['pid']),'-n','ip','-j','link'],text=True))
        names={l['ifname'] for l in links}
        expected={'lo','swlan','swwan','swtun','taplan','tapwan','taptun','vadmin','vordinary','vserver','vupstream','voutside','voverlay'}
        if not names.issubset(expected|{'vmlink_a','vmlink_b'}): raise RuntimeError('unexpected interface in lab namespace')
        return data['pid'],names
    a,names_a=process(first);b,names_b=process(second)
    if a==b: raise RuntimeError('companion must be a different lab')
    def ip(pid,*args): subprocess.run(['sudo','-n','nsenter','-t',str(pid),'-n','ip',*args],check=True)
    if 'vmlink_a' in names_a and 'vmlink_b' in names_b: return
    if 'vmlink_a' in names_a or 'vmlink_b' in names_b: raise RuntimeError('incomplete existing lab link')
    ip(a,'link','add','vmlink_a','type','veth','peer','name','vmlink_b')
    try:
        ip(a,'link','set','vmlink_b','netns',str(b))
        ip(a,'link','set','vmlink_a','master','swwan');ip(a,'link','set','vmlink_a','up')
        ip(b,'link','set','vmlink_b','master','swwan');ip(b,'link','set','vmlink_b','up')
    except Exception:
        ip(a,'link','del','vmlink_a')
        raise
