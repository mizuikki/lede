"""Real libuci persistence and shared/RPC delta preservation on the guest."""
import json
import shlex
from fix_common import guest as _guest,record,save,restore
from driver import request
from upgrade import prepare,package
SELF='/usr/libexec/docker-fw4-bridge '

def guest(work, command, ok=True):
    return _guest(work,'set -eu; '+command,ok)



def test(work):
    rows=[]
    save(work,'dfw-uci-isolation')
    guest(work,'cp /etc/config/firewall /root/dfw-uci-firewall; /etc/init.d/cron stop')
    def baseline():
        guest(work,'cp /etc/config/firewall /tmp/dfw-uci-disk; uci changes firewall >/tmp/dfw-uci-delta; ucode -e \'import {stat} from "fs"; let s=stat("/etc/config/firewall"); print(s.ino," ",s.mtime,"\\n");\'  >/tmp/dfw-uci-stat')
    def unchanged(stat=False):
        guest(work,'cmp /tmp/dfw-uci-disk /etc/config/firewall; uci changes firewall >/tmp/dfw-uci-after; cmp /tmp/dfw-uci-delta /tmp/dfw-uci-after'+('; ucode -e \'import {stat} from "fs"; let s=stat("/etc/config/firewall"); print(s.ino," ",s.mtime,"\\n");\'  >/tmp/dfw-uci-stat-after; cmp /tmp/dfw-uci-stat /tmp/dfw-uci-stat-after' if stat else ''))
    def clear():
        for n in ('review_unrelated','dfb_review','dfbx_review'):
            guest(work,'uci -q revert firewall.'+n+' || true')
    try:
        for enabled in (False,True):
            guest(work,'uci set docker-fw4-bridge.main.enabled='+('1' if enabled else '0')+'; uci commit docker-fw4-bridge; '+SELF+'reload')
            for names in ((),('review_unrelated',),('dfb_review',),('review_unrelated','dfb_review'),('dfbx_review',)):
                for name in names:
                    guest(work,'uci set firewall.'+name+'=rule; uci set firewall.'+name+'.enabled=0')
                baseline()
                for action in ('reload','start'):
                    guest(work,SELF+action)
                    unchanged(stat=True)
                record(work,'uci-isolation',rows,('enabled' if enabled else 'disabled')+' reload/start preserves '+str(names),'disk bytes, inode/mtime and exact shared deltas unchanged')
                clear()
        guest(work,'uci set firewall.review_unrelated=rule; uci set firewall.review_unrelated.enabled=0; uci delete firewall.dfb_wake; uci commit firewall; uci delete firewall.review_unrelated; uci commit firewall; uci set firewall.review_unrelated=rule; uci set firewall.review_unrelated.enabled=0')
        baseline()
        for action in ('reload','start'):
            r=guest(work,SELF+action,False)
            if r['rc']==0: raise AssertionError('pending include persistence must refuse: '+action)
            unchanged(stat=True)
            guest(work,'nft list chain inet docker_site_guard forward_guard >/dev/null')
        record(work,'uci-isolation',rows,'missing include refuses persistence before changing protection','pending rule/disk preserved and static chain retained')
        guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection');unchanged(stat=True)
        record(work,'uci-isolation',rows,'preparation with no owned include needs no persistence','explicit isolated cleanup succeeds while pending rule stays pending')
        clear();guest(work,SELF+'reload')
        guest(work,'uci set firewall.dfb_wake.path=/tmp/third-party.sh; uci commit firewall')
        baseline()
        if guest(work,SELF+'reload',False)['rc']==0: raise AssertionError('foreign same-name include accepted')
        unchanged(stat=True)
        guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection');unchanged(stat=True)
        record(work,'uci-isolation',rows,'cleanup retains a foreign same-name UCI include','actual section body unchanged after isolated preparation')
        guest(work,'cp /root/dfw-uci-firewall /etc/config/firewall; '+SELF+'reload')
        record(work,'uci-isolation',rows,'same-name include with a foreign path is not adopted','full persistent object retained, reload refuses')
        # A pending same-name type change must also be detected, not only its path.
        guest(work,'uci set firewall.dfb_wake.type=nftables');baseline()
        if guest(work,SELF+'reload',False)['rc']==0: raise AssertionError('pending foreign type accepted')
        unchanged(stat=True);guest(work,'uci revert firewall.dfb_wake')
        record(work,'uci-isolation',rows,'pending same-name include content conflict is preserved','option type remains pending, no write')
        # Retired raw include names are unknown external sections, even when
        # they resemble former package paths. No compatibility cleanup owns them.
        for entry in ('definitions','forward','input','allow','guard'):
            guest(work,"uci set firewall.dfb_"+entry+"=include; uci set firewall.dfb_"+entry+".type=nftables; uci set firewall.dfb_"+entry+".path=/var/run/docker-fw4-bridge/"+entry+".nft; uci set firewall.dfb_"+entry+".enabled=0; uci commit firewall")
        guest(work,'uci set firewall.dfb_review=rule; uci set firewall.dfb_review.enabled=0')
        baseline();guest(work,SELF+'reload');unchanged(stat=True)
        record(work,'uci-isolation',rows,'unknown raw include names and pending changes are untouched','all five disabled external sections preserved byte-for-byte')
        clear();guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection')
        for entry in ('definitions','forward','input','allow','guard'):
            guest(work,'test "$(uci get firewall.dfb_'+entry+'.path)" = /var/run/docker-fw4-bridge/'+entry+'.nft')
        record(work,'uci-isolation',rows,'preparation cleans only the current wake include','all five unknown raw include sections retained')
        guest(work,'cp /root/dfw-uci-firewall /etc/config/firewall; '+SELF+'reload; '+SELF+'sync')
        # Stop never persists configuration; disable changes only its own main option.
        guest(work,'uci set firewall.review_unrelated=rule; uci set firewall.review_unrelated.enabled=0');baseline()
        guest(work,SELF+'stop');unchanged(stat=True)
        guest(work,SELF+'reload; '+SELF+'disable');unchanged(stat=True)
        record(work,'uci-isolation',rows,'stop/disable leave firewall pending state intact','stop withdraws; disable persists only package main.enabled')
        clear();guest(work,'uci set docker-fw4-bridge.main.enabled=1; uci commit docker-fw4-bridge; '+SELF+'reload; '+SELF+'sync; uci set docker-fw4-bridge.main.permission_ttl=240; cp /etc/config/docker-fw4-bridge /tmp/dfw-own-disk; uci changes docker-fw4-bridge >/tmp/dfw-own-delta')
        if guest(work,SELF+'disable',False)['rc']==0: raise AssertionError('disable committed an unrelated own-package delta')
        if guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection',False)['rc']==0: raise AssertionError('preparation ignored pending own-package options')
        guest(work,'cmp /tmp/dfw-own-disk /etc/config/docker-fw4-bridge; uci changes docker-fw4-bridge >/tmp/dfw-own-after; cmp /tmp/dfw-own-delta /tmp/dfw-own-after; test "$(uci -q get docker-fw4-bridge.main.enabled)" = 1; ! test -f /var/run/docker-fw4-bridge/stopped || exit 1; uci revert docker-fw4-bridge.main.permission_ttl')
        record(work,'uci-isolation',rows,'disable and preparation preserve pending own-package options','disk/delta/active state retained')
        guest(work,SELF+'reload; '+SELF+'sync; uci set firewall.review_unrelated=rule; uci set firewall.review_unrelated.enabled=0');baseline()
        if guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection',False)['rc']==0: raise AssertionError('prepare persisted unrelated pending firewall change')
        unchanged(stat=True);guest(work,'nft list chain inet docker_site_guard forward_guard >/dev/null; ! test -f /var/run/docker-fw4-bridge/uninstall-safe || exit 1')
        if guest(work,'opkg remove docker-fw4-bridge',False)['rc']==0: raise AssertionError('unprepared removal succeeded')
        unchanged(stat=True);guest(work,'/etc/init.d/docker-fw4-bridge enable')
        record(work,'uci-isolation',rows,'prepare/removal refuse before kernel cleanup with shared pending changes','guard, disk, pending object retained; no safe marker')
        clear()
        # An RPC session has its own delta directory. Grant only this disposable
        # session UCI rights via the native session API; no password is needed.
        raw=guest(work,"ubus call session create '{\"timeout\":300}'")['output'].replace('\r','')
        start=raw.index('{',raw.index('\n'));session=json.JSONDecoder().raw_decode(raw[start:])[0]['ubus_rpc_session']
        def rpc(method,payload):
            payload['ubus_rpc_session']=session
            return guest(work,'ubus call uci '+method+' '+shlex.quote(json.dumps(payload)))['output']
        guest(work,'ubus call session grant '+shlex.quote(json.dumps({'ubus_rpc_session':session,'scope':'uci','objects':[['firewall','read'],['firewall','write']]})))
        try:
            rpc('add',{'config':'firewall','type':'rule','name':'review_rpc','values':{'enabled':'0'}})
            before=rpc('changes',{'config':'firewall'})
            guest(work,'uci changes firewall | grep -q review_rpc && exit 1 || :; cp /etc/config/firewall /tmp/dfw-rpc-disk; uci delete firewall.dfb_wake; uci commit firewall; '+SELF+'reload')
            after=rpc('changes',{'config':'firewall'})
            # Parse the native response instead of comparing echoed shell markers.
            def body(text):
                text=text.replace('\r','');return json.JSONDecoder().raw_decode(text[text.index('{',text.index('\n')):])[0]
            if body(before)!=body(after) or not body(after)['changes']:raise AssertionError('RPC delta changed')
            guest(work,"! grep -q review_rpc /etc/config/firewall || exit 1; test \"$(uci get firewall.dfb_wake.path)\" = /usr/share/docker-fw4-bridge/firewall.include")
            record(work,'uci-isolation',rows,'independent RPC delta survives a real include persistence','shared CLI has no RPC delta; native session changes unchanged and not committed')
            rpc('revert',{'config':'firewall'})
        finally:
            guest(work,'ubus call session destroy '+shlex.quote(json.dumps({'ubus_rpc_session':session})))
        # Real higher-version lifecycle is isolated from remote feeds.
        command,version=prepare(work)
        guest(work,'uci set firewall.review_unrelated=rule; uci set firewall.review_unrelated.enabled=0');baseline()
        guest(work,command);unchanged(stat=True)
        guest(work,"opkg status docker-fw4-bridge | grep -q 'Version: "+version+"'")
        record(work,'uci-isolation',rows,'real opkg upgrade preserves unrelated shared deltas','higher-version hook, actual disk and pending-state comparison')
        clear()
        # Make only the private UCI commit fail after its validation. Guard and
        # active authorization must still exist because prepare persists first.
        guest(work,"mv /usr/bin/ucode /usr/bin/ucode.dfw-uci; printf '%s\\n' '#!/bin/sh' 'case \"$*\" in *settings.uc*) case \"$*\" in *check*) ;; *) exit 42;; esac;; esac' 'exec /usr/bin/ucode.dfw-uci \"$@\"' >/usr/bin/ucode; chmod +x /usr/bin/ucode")
        try:
            baseline()
            if guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection',False)['rc']==0:raise AssertionError('UCI write failure accepted')
            unchanged(stat=True);guest(work,'nft list chain inet docker_site_guard forward_guard >/dev/null; test ! -f /var/run/docker-fw4-bridge/stopped; nft list set inet fw4 dfb_sources | grep -q "elements ="')
            record(work,'uci-isolation',rows,'UCI commit failure keeps current effective protection','actual source set still populated, static guard/disk unchanged')
        finally:
            guest(work,'mv /usr/bin/ucode.dfw-uci /usr/bin/ucode')
        guest(work,SELF+'reload; '+SELF+'sync')
        # Inject a real shared delta between plan and native commit; preparation
        # must refuse before removing any current kernel protection.
        for kind in ('pending','owned','unrelated-disk'):
            guest(work,SELF+'reload; '+SELF+'sync; cp /etc/config/firewall /tmp/dfw-race-disk')
            injection={
                'pending':'uci set firewall.review_race=rule; uci set firewall.review_race.enabled=0',
                'owned':'uci set firewall.dfb_wake.path=/tmp/foreign-race.sh; uci commit firewall',
                'unrelated-disk':'uci set firewall.review_disk=rule; uci set firewall.review_disk.enabled=0; uci commit firewall',
            }[kind]
            wrapper='#!/bin/sh\ncase "$*" in *settings.uc*commit*) '+injection+';; esac\nexec /usr/bin/ucode.dfw-race "$@"\n'
            guest(work,'mv /usr/bin/ucode /usr/bin/ucode.dfw-race; printf %s '+shlex.quote(wrapper)+' >/usr/bin/ucode; chmod +x /usr/bin/ucode')
            try:
                r=guest(work,SELF+'prepare-uninstall --isolated-or-equivalent-protection',False)
                if (r['rc']==0)!=(kind=='unrelated-disk'):raise AssertionError('UCI concurrent mutation result: '+kind)
            finally:
                guest(work,'mv /usr/bin/ucode.dfw-race /usr/bin/ucode')
            if kind=='pending':
                guest(work,'cmp /tmp/dfw-race-disk /etc/config/firewall; uci changes firewall | grep -q review_race; nft list chain inet docker_site_guard forward_guard >/dev/null; ! test -f /var/run/docker-fw4-bridge/stopped || exit 1; uci revert firewall.review_race')
            elif kind=='owned':
                guest(work,'test "$(uci get firewall.dfb_wake.path)" = /tmp/foreign-race.sh; nft list chain inet docker_site_guard forward_guard >/dev/null; ! test -f /var/run/docker-fw4-bridge/stopped || exit 1; cp /tmp/dfw-race-disk /etc/config/firewall')
            else:
                guest(work,'test "$(uci get firewall.review_disk)" = rule; ! uci -q get firewall.dfb_wake || exit 1; uci delete firewall.review_disk; uci commit firewall')
            record(work,'uci-isolation',rows,'concurrent '+kind+' update between planning and commit is preserved','actual shared delta, owned section and unrelated disk change checked')
        guest(work,SELF+'reload; '+SELF+'sync')
    finally:
        clear();guest(work,'uci -q revert firewall.dfb_wake || true; cp /root/dfw-uci-firewall /etc/config/firewall; /etc/init.d/docker-fw4-bridge enable')
        restore(work,'dfw-uci-isolation')
    print(f'{len(rows)} real UCI isolation checks passed')
