include $(TOPDIR)/rules.mk

PKG_NAME:=easytier-noweb
PKG_VERSION:=2.7.0
PKG_RELEASE:=1
PKG_LICENSE:=LGPL-3.0-only
PKG_LICENSE_FILES:=LICENSE
PKG_SOURCE:=easytier-linux-x86_64-v$(PKG_VERSION).zip
PKG_SOURCE_URL:=https://github.com/EasyTier/EasyTier/releases/download/v$(PKG_VERSION)
PKG_HASH:=442238912065537c280869089217303e3d2813e9c5d2a6b14deaf25667065aa2
PKG_BUILD_DIR:=$(BUILD_DIR)/$(PKG_NAME)-$(PKG_VERSION)
PKG_SOURCE_FORMAT:=zip
PKGARCH:=x86_64
RSTRIP:=:

include $(INCLUDE_DIR)/package.mk

define Package/easytier-noweb
  SECTION:=net
  CATEGORY:=Network
  TITLE:=EasyTier Core and CLI without a web service
  URL:=https://github.com/EasyTier/EasyTier
  DEPENDS:=@x86_64 +kmod-tun
endef

define Package/easytier-noweb/description
 EasyTier Core 2.7.0 and CLI for x86_64 OpenWrt systems. This package keeps
 the official upstream executables and does not include the upstream web UI.
endef

define Build/Prepare
	rm -rf $(PKG_BUILD_DIR)
	mkdir -p $(PKG_BUILD_DIR)
	unzip -q -j $(DL_DIR)/$(PKG_SOURCE) 'easytier-linux-x86_64/easytier-core' 'easytier-linux-x86_64/easytier-cli' -d $(PKG_BUILD_DIR)
	$(INSTALL_DATA) ./LICENSE $(PKG_BUILD_DIR)/LICENSE
	@test -x $(PKG_BUILD_DIR)/easytier-core -a -x $(PKG_BUILD_DIR)/easytier-cli || { echo 'EasyTier release archive is missing Core or CLI' >&2; exit 1; }
endef

define Build/Compile
endef

define Package/easytier-noweb/install
	$(INSTALL_DIR) $(1)/usr/bin
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/easytier-core $(1)/usr/bin/easytier-core
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/easytier-cli $(1)/usr/bin/easytier-cli
	$(INSTALL_DIR) $(1)/usr/share/licenses/easytier-noweb
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/LICENSE $(1)/usr/share/licenses/easytier-noweb/LICENSE
endef

$(eval $(call BuildPackage,easytier-noweb))
