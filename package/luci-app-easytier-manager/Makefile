include $(TOPDIR)/rules.mk

LUCI_TITLE:=EasyTier multi-network manager
LUCI_DESCRIPTION:=Manage independent EasyTier Core instances from LuCI.
LUCI_DEPENDS:=+luci-base +rpcd-mod-ucode +easytier-manager
LUCI_PKGARCH:=all

PKG_NAME:=luci-app-easytier-manager
PKG_VERSION:=1.0.0
PKG_RELEASE:=1
PKG_PO_VERSION:=1.0.0
PKG_LICENSE:=Proprietary MIT
PKG_LICENSE_FILES:=files/LICENSE.toml-patch

# call BuildPackage - OpenWrt buildroot package discovery signature
include $(TOPDIR)/feeds/luci/luci.mk
