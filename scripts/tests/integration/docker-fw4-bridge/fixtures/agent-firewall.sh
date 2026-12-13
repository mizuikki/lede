#!/bin/sh
set -eu
uci set firewall.dfw_agent=zone
uci set firewall.dfw_agent.name=dagent
uci set firewall.dfw_agent.device=dbr-agent
uci set firewall.dfw_agent.input=REJECT
uci set firewall.dfw_agent.output=ACCEPT
uci set firewall.dfw_agent.forward=REJECT
for spec in 'lan br-lan 192.0.2.91/32' 'overlay dfwet0 10.203.0.1/32'; do
	set -- $spec; id=$1; device=$2; source=$3
	uci set "firewall.dfw_agent_$id=rule"
	uci set "firewall.dfw_agent_$id.src=*"
	uci set "firewall.dfw_agent_$id.device=$device"
	uci set "firewall.dfw_agent_$id.direction=in"
	uci set "firewall.dfw_agent_$id.src_ip=$source"
	uci set "firewall.dfw_agent_$id.dest=dagent"
	uci set "firewall.dfw_agent_$id.dest_port=5001"
	uci set "firewall.dfw_agent_$id.proto=tcp"
	uci set "firewall.dfw_agent_$id.target=ACCEPT"
	uci set "firewall.dfw_agent_host_$id=rule"
	uci set "firewall.dfw_agent_host_$id.src=*"
	uci set "firewall.dfw_agent_host_$id.device=$device"
	uci set "firewall.dfw_agent_host_$id.direction=in"
	uci set "firewall.dfw_agent_host_$id.src_ip=$source"
	uci set "firewall.dfw_agent_host_$id.dest_port=5001"
	uci set "firewall.dfw_agent_host_$id.proto=tcp"
	uci set "firewall.dfw_agent_host_$id.target=ACCEPT"
done
uci set firewall.dfw_agent_in_deny=rule
uci set firewall.dfw_agent_in_deny.src='*'
uci set firewall.dfw_agent_in_deny.dest=dagent
uci set firewall.dfw_agent_in_deny.proto=all
uci set firewall.dfw_agent_in_deny.target=REJECT
uci set firewall.dfw_agent_host_deny=rule
uci set firewall.dfw_agent_host_deny.src='*'
uci set firewall.dfw_agent_host_deny.dest_port=5001
uci set firewall.dfw_agent_host_deny.proto=tcp
uci set firewall.dfw_agent_host_deny.target=REJECT
uci commit firewall
fw4 reload
