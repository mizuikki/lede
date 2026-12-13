include $(TOPDIR)/rules.mk

PKG_NAME:=docker-fw4-bridge
PKG_VERSION:=0.1.2
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-only

include $(INCLUDE_DIR)/package.mk

define Package/docker-fw4-bridge
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Explicit Docker IPv4 bridge authorization for fw4
  PKGARCH:=all
  DEPENDS:=+docker +dockerd +firewall4 +nftables-json +ucode +ucode-mod-fs +ucode-mod-uci +ubus +flock +ip-full +busybox
endef

define Package/docker-fw4-bridge/conffiles
/etc/config/docker-fw4-bridge
endef

# A uci-defaults payload would make default_postinst commit every shared UCI
# package. Use a live-only hook and let the native init hook enable the service
# in offline images; first boot creates its owned include through the same code.
define Package/docker-fw4-bridge/postinst
#!/bin/sh
if [ -z "$${IPKG_INSTROOT}" ]; then
  /usr/libexec/docker-fw4-bridge migrate || exit 1
  /etc/init.d/docker-fw4-bridge enable
fi
endef

define Package/docker-fw4-bridge/prerm
#!/bin/sh
if [ -z "$${IPKG_INSTROOT}" ]; then
  if [ "$${PKG_UPGRADE}" = 1 ]; then
    /usr/libexec/docker-fw4-bridge upgrade || exit 1
  else
    /usr/libexec/docker-fw4-bridge uninstall-check || exit 1
  fi
fi
endef

define Build/Compile
endef

define Package/docker-fw4-bridge/postrm
#!/bin/sh
if [ -z "$${IPKG_INSTROOT}" ] && [ "$${PKG_UPGRADE}" != 1 ]; then
  if [ -d /var/run/docker-fw4-bridge ]; then
    exec 9>/var/run/docker-fw4-bridge/lock
    flock -w 90 9 || exit 1
    rm -rf /var/run/docker-fw4-bridge
  fi
fi
endef

define Package/docker-fw4-bridge/install
	$(CP) ./files/* $(1)/
endef

$(eval $(call BuildPackage,docker-fw4-bridge))
