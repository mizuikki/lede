"""Run the existing Playwright CLI inside the lab's management client namespace."""
import json
from pathlib import Path
import shutil
from driver import request

class Browser:
    def __init__(self,work,name='dfw-dockge',role='admin'):
        self.work,self.name,self.role=work,name,role
        self.directory=work/'browser'
        self.directory.mkdir(mode=0o700,exist_ok=True)
        cli=shutil.which('playwright-cli')
        if not cli: raise RuntimeError('playwright-cli is required for real UI acceptance')
        self.prefix=['sh','-c','cd "$1"; shift; exec "$@"','sh',str(self.directory),'env',
                     f'XDG_CACHE_HOME={self.directory}/cache','/usr/bin/node',str(Path(cli).resolve()),f'-s={name}']
    def call(self,*args,private=False):
        r=request(self.work,{'action':'peer','role':self.role,'argv':self.prefix+list(args)})
        if private:
            path=self.directory/'credential-entry.log'
            path.touch(mode=0o600,exist_ok=True);path.chmod(0o600)
            with path.open('a') as f: f.write(r['output'])
            if r['rc']: raise RuntimeError('credential form action failed; private log retained')
        elif r['rc']: raise RuntimeError(r['output'])
        return r['output'] if not private else ''
    def code(self,source,name='operation.js'):
        (self.directory/name).write_text(source)
        return self.call('run-code','--filename='+name)
    def open(self,url):
        return self.call('open',url,'--browser=chrome','--profile='+str(self.directory/(self.name+'-profile')))
    def close(self): return self.call('close')
