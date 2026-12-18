const api = require("../lib/api.js");

const DRAFT_KEY = "draft_note";
const FILTER_KEY = "tag_filter";

Page({
  data: {
    notes: [],
    loading: true,
    error: "",
    activeTag: "",
    draftTitle: "",
    draftBody: "",
    draftTags: "",
    saving: false,
  },

  onLoad() {
    this._reqId = 0;
    this._restoreDraft();
  },

  onShow() {
    cc.storage
      .get(FILTER_KEY)
      .then((tag) => {
        const activeTag = typeof tag === "string" ? tag : "";
        this.setData({ activeTag });
        this.loadNotes(activeTag);
      })
      .catch(() => {
        this.loadNotes(this.data.activeTag);
      });
  },

  _restoreDraft() {
    cc.storage
      .get(DRAFT_KEY)
      .then((draft) => {
        if (draft && typeof draft === "object") {
          this.setData({
            draftTitle: typeof draft.title === "string" ? draft.title : "",
            draftBody: typeof draft.body === "string" ? draft.body : "",
            draftTags: typeof draft.tags === "string" ? draft.tags : "",
          });
        }
      })
      .catch(() => {});
  },

  _persistDraft(next) {
    const title = next.draftTitle !== undefined ? next.draftTitle : this.data.draftTitle;
    const body = next.draftBody !== undefined ? next.draftBody : this.data.draftBody;
    const tags = next.draftTags !== undefined ? next.draftTags : this.data.draftTags;
    if (!title && !body && !tags) {
      cc.storage.remove(DRAFT_KEY).catch(() => {});
      return;
    }
    cc.storage.set(DRAFT_KEY, { title, body, tags }).catch(() => {});
  },

  loadNotes(tag) {
    const reqId = (this._reqId || 0) + 1;
    this._reqId = reqId;
    this.setData({ loading: true, error: "" });
    api
      .listNotes(tag)
      .then((notes) => {
        if (this._reqId !== reqId) return;
        this.setData({ notes, loading: false, error: "" });
      })
      .catch((err) => {
        if (this._reqId !== reqId) return;
        this.setData({ loading: false, error: api.errorMessage(err) });
      });
  },

  onRetry() {
    this.loadNotes(this.data.activeTag);
  },

  onTitleInput(e) {
    const value = e.detail.value || "";
    this.setData({ draftTitle: value });
    this._persistDraft({ draftTitle: value });
  },

  onBodyInput(e) {
    const value = e.detail.value || "";
    this.setData({ draftBody: value });
    this._persistDraft({ draftBody: value });
  },

  onTagsInput(e) {
    const value = e.detail.value || "";
    this.setData({ draftTags: value });
    this._persistDraft({ draftTags: value });
  },

  onCreate() {
    if (this.data.saving) return;
    const title = this.data.draftTitle.trim();
    if (!title) {
      cc.showToast({ title: "Enter a title first" });
      return;
    }
    // The inputs stay editable while the request is in flight: remember what
    // was sent and clear the draft only if nobody typed since.
    const sent = {
      draftTitle: this.data.draftTitle,
      draftBody: this.data.draftBody,
      draftTags: this.data.draftTags,
    };
    const payload = {
      title,
      body: sent.draftBody,
      tags: api.parseTagsInput(sent.draftTags),
    };
    this.setData({ saving: true });
    api
      .createNote(payload)
      .then(() => {
        const unchanged =
          this.data.draftTitle === sent.draftTitle &&
          this.data.draftBody === sent.draftBody &&
          this.data.draftTags === sent.draftTags;
        if (unchanged) {
          this.setData({ draftTitle: "", draftBody: "", draftTags: "", saving: false });
          cc.storage.remove(DRAFT_KEY).catch(() => {});
        } else {
          this.setData({ saving: false });
        }
        this.loadNotes(this.data.activeTag);
      })
      .catch((err) => {
        this.setData({ saving: false });
        cc.showToast({ title: api.errorMessage(err) });
      });
  },

  onClearFilter() {
    this.setData({ activeTag: "" });
    cc.storage.remove(FILTER_KEY).catch(() => {});
    this.loadNotes("");
  },

  onOpenNote(e) {
    const id = e.dataset && e.dataset.id;
    if (!id) return;
    cc.navigateTo({ url: "note?id=" + encodeURIComponent(id) });
  },
});
