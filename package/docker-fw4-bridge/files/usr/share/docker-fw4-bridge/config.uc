import { cursor } from 'uci';
import { fail, validate } from './policy.uc';
export function read_config(persistent, tolerant) {
	let u=cursor(), raw={targets:[],networks:[],coverage:[]};
	// Absolute-path loading disables libuci delta replay for the persisted view.
	let loaded=u.load(persistent?'/etc/config/docker-fw4-bridge':'docker-fw4-bridge');
	if (!loaded && !tolerant) fail('configuration missing or malformed');
	for (let spec in [['globals','main'],['ingress_guard','site']]) u.foreach('docker-fw4-bridge',spec[0],s=>{
		if ((s['.name']!=spec[1] || raw[spec[1]]) && !tolerant) fail('single '+spec[0]+' section must be named '+spec[1]);
		raw[spec[1]]=s;
	});
	u.foreach('docker-fw4-bridge','ingress_target',s=>push(raw.targets,s));
	u.foreach('docker-fw4-bridge','network',s=>push(raw.networks,s));
	u.foreach('docker-fw4-bridge','coverage',s=>push(raw.coverage,s));
	return {u,raw,loaded};
}
export function authority(u, raw) {
	let result={own:raw,firewall:[],network:[],devices:[]};
	u.foreach('firewall','zone',s=>push(result.firewall,{name:s.name,device:s.device,network:s.network,subnet:s.subnet}));
	u.foreach('network','interface',s=>push(result.network,{name:s['.name'],device:s.device}));
	u.foreach('network','device',s=>push(result.devices,{name:s.name,type:s.type}));
	return result;
}
export function configuration() {
	let r=read_config(); return {...r,c:validate(r.raw)};
}
