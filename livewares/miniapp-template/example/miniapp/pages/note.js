const api = require("../lib/api.js");

Page({
  data: {
    id: "",
    note: null,
    loading: true,
    error: "",
    editing: false,
    editTitle: "",
    editBody: "",
    editTags: "",
    saving: false,
  },

  onLoad(query) {
    this._reqId = 0;
    const id = query && query.id ? String(query.id) : "";
    this.setData({ id });
    if (!id) {
      this.setData({ loading: false, error: "Missing note id." });
      return;
    }
    this.loadNote(id);
  },

  _setNavTitle(title) {
    if (typeof cc.setNavigationBarTitle === "function" && title) {
      cc.setNavigationBarTitle({ title });
    }
  },

  loadNote(id) {
    const reqId = (this._reqId || 0) + 1;
    this._reqId = reqId;
    this.setData({ loading: true, error: "" });
    api
      .getNote(id)
      .then((note) => {
        if (this._reqId !== reqId) return;
        this.setData({
          note,
          loading: false,
          error: "",
          editTitle: note.title || "",
          editBody: note.body || "",
          editTags: (note.tags || []).join(", "),
        });
        this._setNavTitle(note.title);
      })
      .catch((err) => {
        if (this._reqId !== reqId) return;
        this.setData({ loading: false, error: api.errorMessage(err) });
      });
  },

  onRetry() {
    if (this.data.id) this.loadNote(this.data.id);
  },

  onStartEdit() {
    const note = this.data.note;
    if (!note) return;
    this.setData({
      editing: true,
      editTitle: note.title || "",
      editBody: note.body || "",
      editTags: (note.tags || []).join(", "),
    });
  },

  onCancelEdit() {
    this.setData({ editing: false });
  },

  onTitleInput(e) {
    this.setData({ editTitle: e.detail.value || "" });
  },

  onBodyInput(e) {
    this.setData({ editBody: e.detail.value || "" });
  },

  onTagsInput(e) {
    this.setData({ editTags: e.detail.value || "" });
  },

  onSaveEdit() {
    if (this.data.saving || !this.data.id) return;
    const title = this.data.editTitle.trim();
    if (!title) {
      cc.showToast({ title: "Title cannot be empty" });
      return;
    }
    const payload = {
      title,
      body: this.data.editBody,
      tags: api.parseTagsInput(this.data.editTags),
    };
    this.setData({ saving: true });
    api
      .updateNote(this.data.id, payload)
      .then((note) => {
        this.setData({
          note,
          editing: false,
          saving: false,
          editTitle: note.title || "",
          editBody: note.body || "",
          editTags: (note.tags || []).join(", "),
        });
        this._setNavTitle(note.title);
        cc.showToast({ title: "Saved" });
      })
      .catch((err) => {
        this.setData({ saving: false });
        cc.showToast({ title: api.errorMessage(err) });
      });
  },

  onShare() {
    const note = this.data.note;
    if (!note) return;
    cc.share({
      path: "#/note/" + note.id,
      title: note.title,
      desc: (note.body || "").slice(0, 80),
    }).catch(() => {
      cc.showToast({ title: "Share cancelled" });
    });
  },

  onDelete() {
    const id = this.data.id;
    if (!id) return;
    cc.showModal({
      title: "Delete note",
      content: "This permanently deletes the note.",
      confirmText: "Delete",
      cancelText: "Cancel",
    })
      .then((res) => {
        if (!res || !res.confirm) return;
        return api.deleteNote(id).then(() => {
          cc.showToast({ title: "Deleted" });
          cc.navigateBack();
        });
      })
      .catch((err) => {
        if (err && err.code) cc.showToast({ title: api.errorMessage(err) });
      });
  },
});
