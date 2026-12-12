include $(TOPDIR)/rules.mk

PKG_NAME:=docker-fw4-bridge
PKG_VERSION:=0.1.0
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

define Package/docker-fw4-bridge/prerm
#!/bin/sh
if [ -z "$${IPKG_INSTROOT}" ] && [ "$${PKG_UPGRADE}" != 1 ]; then
  if nft list table inet docker_site_guard >/dev/null 2>&1 && [ ! -f /var/run/docker-fw4-bridge/uninstall-safe ]; then
    echo 'Keep protection in place: run prepare-uninstall after isolating publishing or installing equivalent protection.' >&2
    exit 1
  fi
fi
endef

define Build/Compile
endef

define Package/docker-fw4-bridge/install
	$(CP) ./files/* $(1)/
endef

$(eval $(call BuildPackage,docker-fw4-bridge))
