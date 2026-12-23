const api = require("../lib/api.js");

const FILTER_KEY = "tag_filter";

Page({
  data: {
    tags: [],
    loading: true,
    error: "",
  },

  onLoad() {
    this._reqId = 0;
  },

  onShow() {
    this.loadTags();
  },

  loadTags() {
    const reqId = (this._reqId || 0) + 1;
    this._reqId = reqId;
    this.setData({ loading: true, error: "" });
    api
      .listTags()
      .then((tags) => {
        if (this._reqId !== reqId) return;
        this.setData({ tags, loading: false, error: "" });
      })
      .catch((err) => {
        if (this._reqId !== reqId) return;
        this.setData({ loading: false, error: api.errorMessage(err) });
      });
  },

  onRetry() {
    this.loadTags();
  },

  onPickTag(e) {
    const tag = e.dataset && e.dataset.tag;
    if (!tag) return;
    cc.storage
      .set(FILTER_KEY, tag)
      .catch(() => {})
      .then(() => cc.switchTab({ url: "notes" }));
  },

  onShowAll() {
    cc.storage
      .remove(FILTER_KEY)
      .catch(() => {})
      .then(() => cc.switchTab({ url: "notes" }));
  },
});
