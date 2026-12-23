<view class="page">
  <view class="card tag-item" hover-class="pressed" bindtap="onShowAll">
    <text class="tag-name">All notes</text>
    <text class="muted">Clear filter</text>
  </view>

  <view class="card state-box" if="{{loading}}">
    <text class="state-msg">Loading tags...</text>
  </view>
  <view class="card state-box" elif="{{error}}">
    <text class="state-msg">{{error}}</text>
    <button class="btn" hover-class="pressed" bindtap="onRetry">Retry</button>
  </view>
  <view class="card state-box" elif="{{tags.length === 0}}">
    <text class="state-msg">No tags yet. Add comma-separated tags when creating a note.</text>
  </view>
  <block else>
    <view
      class="card tag-item"
      for="{{tags}}"
      for-item="item"
      key="tag"
      data-tag="{{item.tag}}"
      hover-class="pressed"
      bindtap="onPickTag"
    >
      <text class="tag-name">#{{item.tag}}</text>
      <text class="tag-count">{{item.count}}</text>
    </view>
  </block>
</view>
