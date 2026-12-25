# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk

PKG_NAME:=dri-render-permissions
PKG_VERSION:=0.1.0
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-only

include $(INCLUDE_DIR)/package.mk

define Package/dri-render-permissions
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Grant render group access to DRM render nodes
  DEPENDS:=+procd
  PKGARCH:=all
  USERID:=:render=109
endef

define Package/dri-render-permissions/description
 Allocates the render group (GID 109) and grants it read/write access (0660)
 to DRM render character devices (/dev/dri/renderD*) via hotplug and boot
 initialization, without altering card devices.
endef

define Build/Compile
endef

define Package/dri-render-permissions/install
	$(INSTALL_DIR) $(1)/lib
	$(INSTALL_DATA) ./files/lib/dri-render-permissions.sh $(1)/lib/dri-render-permissions.sh
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/etc/init.d/dri-render-permissions $(1)/etc/init.d/dri-render-permissions
	$(INSTALL_DIR) $(1)/etc/hotplug.d/drm
	$(INSTALL_DATA) ./files/etc/hotplug.d/drm/50-dri-render-permissions $(1)/etc/hotplug.d/drm/50-dri-render-permissions
endef

$(eval $(call BuildPackage,dri-render-permissions))
