App({
  globalData: {
    systemInfo: null,
  },

  onLaunch() {
    this.globalData.systemInfo = cc.getSystemInfo();
  },

  onShow() {
    this.globalData.systemInfo = cc.getSystemInfo();
  },
});
