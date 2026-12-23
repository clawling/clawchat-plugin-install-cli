<view class="page">
  <view class="card">
    <input
      class="field"
      placeholder="New note title"
      value="{{draftTitle}}"
      bindinput="onTitleInput"
      bindconfirm="onCreate"
    />
    <textarea
      class="field note-textarea"
      placeholder="Write a note..."
      value="{{draftBody}}"
      bindinput="onBodyInput"
    />
    <input
      class="field"
      placeholder="Tags (comma-separated)"
      value="{{draftTags}}"
      bindinput="onTagsInput"
      bindconfirm="onCreate"
    />
    <button class="btn" hover-class="pressed" bindtap="onCreate">
      <text if="{{saving}}">Saving...</text>
      <text else>Add note</text>
    </button>
  </view>

  <view class="filter-bar card" if="{{activeTag}}">
    <text class="muted">Filtered by #{{activeTag}}</text>
    <button class="btn btn-secondary btn-sm" hover-class="pressed" bindtap="onClearFilter">Clear</button>
  </view>

  <view class="card state-box" if="{{loading}}">
    <text class="state-msg">Loading notes...</text>
  </view>
  <view class="card state-box" elif="{{error}}">
    <text class="state-msg">{{error}}</text>
    <button class="btn" hover-class="pressed" bindtap="onRetry">Retry</button>
  </view>
  <view class="card state-box" elif="{{notes.length === 0}}">
    <text class="state-msg">No notes yet. Add your first one above.</text>
  </view>
  <block else>
    <view
      class="card note-item"
      for="{{notes}}"
      for-item="note"
      key="id"
      data-id="{{note.id}}"
      hover-class="pressed"
      bindtap="onOpenNote"
    >
      <text class="note-title">{{note.title}}</text>
      <text class="note-preview" if="{{note.body}}">{{note.body}}</text>
      <view class="tag-row" if="{{note.tags.length > 0}}">
        <text class="tag-chip" for="{{note.tags}}" for-item="tag" key="*this">#{{tag}}</text>
      </view>
    </view>
  </block>
</view>
