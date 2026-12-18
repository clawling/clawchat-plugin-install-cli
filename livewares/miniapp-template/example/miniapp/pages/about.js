Page({
  data: {
    version: "1.0.0",
    runtime: "",
    platform: "",
    theme: "",
    lang: "",
    userId: "",
  },

  onShow() {
    const info = cc.getSystemInfo() || {};
    const viewer = cc.getViewer() || {};
    this.setData({
      version: info.appVersion || info.version || "1.0.0",
      runtime: info.runtime !== undefined ? String(info.runtime) : "1",
      platform: info.platform || "unknown",
      theme: info.theme || "light",
      lang: info.lang || "en",
      userId: viewer.userId || "",
    });
  },

  onAskAgent() {
    cc.openChat({ draft: "Help me organize my Pocket Notes." }).catch(() => {
      cc.showToast({ title: "Chat unavailable" });
    });
  },

  onOpenWelcome() {
    cc.navigateTo({ url: "welcome" });
  },
});
