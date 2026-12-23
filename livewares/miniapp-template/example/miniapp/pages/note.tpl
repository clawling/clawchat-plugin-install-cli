<view class="page">
  <view class="card state-box" if="{{loading}}">
    <text class="state-msg">Loading note...</text>
  </view>
  <view class="card state-box" elif="{{error}}">
    <text class="state-msg">{{error}}</text>
    <button class="btn" hover-class="pressed" bindtap="onRetry">Retry</button>
  </view>
  <block elif="{{note}}">
    <view class="card" if="{{editing}}">
      <input class="field" placeholder="Title" value="{{editTitle}}" bindinput="onTitleInput" />
      <textarea class="field edit-body" placeholder="Body" value="{{editBody}}" bindinput="onBodyInput" />
      <input class="field" placeholder="Tags (comma-separated)" value="{{editTags}}" bindinput="onTagsInput" />
      <view class="btn-row">
        <button class="btn" hover-class="pressed" bindtap="onSaveEdit">
          <text if="{{saving}}">Saving...</text>
          <text else>Save</text>
        </button>
        <button class="btn btn-secondary" hover-class="pressed" bindtap="onCancelEdit">Cancel</button>
      </view>
    </view>

    <view class="card" else>
      <text class="detail-title">{{note.title}}</text>
      <text class="detail-body" if="{{note.body}}">{{note.body}}</text>
      <text class="muted" else>No content yet.</text>
      <view class="tag-row" if="{{note.tags.length > 0}}">
        <text class="tag-chip" for="{{note.tags}}" for-item="tag" key="*this">#{{tag}}</text>
      </view>
      <view class="btn-row actions-row">
        <button class="btn" hover-class="pressed" bindtap="onStartEdit">Edit</button>
        <button class="btn btn-secondary" hover-class="pressed" bindtap="onShare">Share</button>
        <button class="btn btn-danger" hover-class="pressed" bindtap="onDelete">Delete</button>
      </view>
    </view>
  </block>
</view>
