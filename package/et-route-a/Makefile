include $(TOPDIR)/rules.mk

PKG_NAME:=et-route-a
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

define Package/et-route-a
  SECTION:=net
  CATEGORY:=Network
  SUBMENU:=VPN
  TITLE:=Route A EasyTier and isolated HTTP proxy configuration
  DEPENDS:=+easytier-noweb +sing-box +jsonfilter +procd-ujail
  PKGARCH:=all
  USERID:=etproxy=5567:etproxy=5567
endef

define Package/et-route-a/description
  Installs fail-closed service templates and manual EasyTier UCI references
  for Route A. No router network or firewall configuration is overwritten.
endef

define Build/Compile
	true
endef

define Package/et-route-a/install
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/etc/init.d/et-http-proxy $(1)/etc/init.d/et-http-proxy
	$(INSTALL_DIR) $(1)/etc/et-http-proxy
	$(INSTALL_DATA) ./files/etc/et-http-proxy/config.json.example $(1)/etc/et-http-proxy/config.json.example
	$(INSTALL_DIR) $(1)/etc/capabilities
	$(INSTALL_DATA) ./files/etc/capabilities/et-http-proxy.json $(1)/etc/capabilities/et-http-proxy.json
	$(INSTALL_DIR) $(1)/usr/share/et-route-a
	$(INSTALL_DATA) ./files/usr/share/et-route-a/* $(1)/usr/share/et-route-a/
endef

$(eval $(call BuildPackage,et-route-a))
