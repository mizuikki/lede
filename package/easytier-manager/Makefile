include $(TOPDIR)/rules.mk

PKG_NAME:=easytier-manager
PKG_VERSION:=1.0.0
PKG_RELEASE:=1
PKG_LICENSE:=Proprietary MIT
PKG_LICENSE_FILES:=src/LICENSE.tomlc17
PKG_BUILD_DIR:=$(BUILD_DIR)/$(PKG_NAME)-$(PKG_VERSION)

include $(INCLUDE_DIR)/package.mk

define Package/easytier-manager
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Multi-instance EasyTier service and manager RPC backend
  DEPENDS:=+easytier-noweb +ip-full +rpcd-mod-ucode +ucode-mod-fs +ucode-mod-uci
endef

define Package/easytier-manager/description
 Manage independent EasyTier Core instances, private TOML drafts, validation,
 rollback and procd lifecycle through an authenticated rpcd ucode API.
endef

define Build/Prepare
	$(INSTALL_DIR) $(PKG_BUILD_DIR)/src
	$(CP) ./src/tomlcheck.c ./src/tomlc17.c ./src/tomlc17.h $(PKG_BUILD_DIR)/src/
endef

define Build/Compile
	$(TARGET_CC) $(TARGET_CFLAGS) $(TARGET_CPPFLAGS) -std=gnu17 -Os -Wall -Wextra \
		-o $(PKG_BUILD_DIR)/easytier-manager-tomlcheck \
		$(PKG_BUILD_DIR)/src/tomlcheck.c $(PKG_BUILD_DIR)/src/tomlc17.c $(TARGET_LDFLAGS) -lm
endef

define Package/easytier-manager/install
$(INSTALL_DIR) $(1)/usr/bin $(1)/usr/libexec $(1)/usr/share/easytier-manager $(1)/usr/share/rpcd/ucode $(1)/usr/share/rpcd/acl.d $(1)/etc/init.d $(1)/etc/config $(1)/etc/uci-defaults $(1)/lib/upgrade/keep.d
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/easytier-manager-tomlcheck $(1)/usr/bin/easytier-manager-tomlcheck
	$(INSTALL_BIN) ./files/usr/libexec/easytier-manager-recover $(1)/usr/libexec/easytier-manager-recover
	$(INSTALL_DATA) ./files/usr/libexec/easytier-manager-recover $(1)/usr/share/easytier-manager/recover.uc
	$(INSTALL_BIN) ./files/etc/init.d/easytier-manager $(1)/etc/init.d/easytier-manager
	$(INSTALL_DATA) ./files/usr/share/rpcd/ucode/luci.easytier-manager $(1)/usr/share/rpcd/ucode/luci.easytier-manager
	$(INSTALL_DATA) ./files/usr/share/easytier-manager/template.toml $(1)/usr/share/easytier-manager/template.toml
	$(INSTALL_DATA) ./files/usr/share/rpcd/acl.d/luci-app-easytier-manager.json $(1)/usr/share/rpcd/acl.d/luci-app-easytier-manager.json
	$(INSTALL_DATA) ./files/etc/config/easytier_manager $(1)/etc/config/easytier_manager
	$(INSTALL_BIN) ./files/etc/uci-defaults/80-easytier-manager $(1)/etc/uci-defaults/80-easytier-manager
	$(INSTALL_DATA) ./files/lib/upgrade/keep.d/easytier-manager $(1)/lib/upgrade/keep.d/easytier-manager
	$(INSTALL_DIR) $(1)/etc/easytier-manager/active $(1)/etc/easytier-manager/drafts $(1)/etc/easytier-manager/last_good $(1)/etc/easytier-manager/pending $(1)/etc/easytier-manager/devices
	chmod 0700 $(1)/etc/easytier-manager $(1)/etc/easytier-manager/active $(1)/etc/easytier-manager/drafts $(1)/etc/easytier-manager/last_good $(1)/etc/easytier-manager/pending $(1)/etc/easytier-manager/devices
	$(INSTALL_DIR) $(1)/usr/share/licenses/easytier-manager
	$(INSTALL_DATA) ./src/LICENSE.tomlc17 $(1)/usr/share/licenses/easytier-manager/LICENSE.tomlc17
endef

define Package/easytier-manager/postinst
#!/bin/sh
[ -n "$${IPKG_INSTROOT:-}" ] || { /etc/init.d/easytier-manager enable >/dev/null 2>&1 || true; /etc/init.d/rpcd reload >/dev/null 2>&1 || true; }
exit 0
endef

$(eval $(call BuildPackage,easytier-manager))
