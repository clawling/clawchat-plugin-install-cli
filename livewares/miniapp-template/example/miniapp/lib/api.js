function parseTagsInput(raw) {
  if (!raw || typeof raw !== "string") return [];
  const out = [];
  const seen = {};
  const parts = raw.split(",");
  for (let i = 0; i < parts.length; i += 1) {
    const tag = parts[i].trim();
    if (tag && !seen[tag] && out.length < 8) {
      seen[tag] = true;
      out.push(tag);
    }
  }
  return out;
}

function errorMessage(err) {
  if (err && err.code === "offline") return "You appear to be offline.";
  if (err && err.code === "timeout") return "The request timed out.";
  if (err && err.code) return "Request failed (" + err.code + ").";
  return "Request failed.";
}

function listNotes(tag) {
  const path = tag ? "/api/notes?tag=" + encodeURIComponent(tag) : "/api/notes";
  return cc.request({ path, method: "GET" }).then((res) => res.data.notes || []);
}

function getNote(id) {
  return cc.request({ path: "/api/notes/" + encodeURIComponent(id), method: "GET" }).then((res) => res.data);
}

function createNote(payload) {
  return cc.request({ path: "/api/notes", method: "POST", data: payload }).then((res) => res.data);
}

function updateNote(id, payload) {
  return cc.request({ path: "/api/notes/" + encodeURIComponent(id), method: "PUT", data: payload }).then((res) => res.data);
}

function deleteNote(id) {
  return cc.request({ path: "/api/notes/" + encodeURIComponent(id), method: "DELETE" });
}

function listTags() {
  return cc.request({ path: "/api/tags", method: "GET" }).then((res) => res.data.tags || []);
}

module.exports = {
  parseTagsInput,
  errorMessage,
  listNotes,
  getNote,
  createNote,
  updateNote,
  deleteNote,
  listTags,
};
