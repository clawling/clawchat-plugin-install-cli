<view class="page">
  <view class="card header-card">
    <image class="app-icon" src="assets/icon.png" />
    <text class="app-name">Pocket Notes</text>
    <text class="muted">Example ClawChat mini app (package mode)</text>
  </view>

  <view class="card">
    <view class="info-row">
      <text class="muted">Version</text>
      <text>{{version}}</text>
    </view>
    <view class="info-row">
      <text class="muted">Runtime</text>
      <text>{{runtime}}</text>
    </view>
    <view class="info-row">
      <text class="muted">Platform</text>
      <text>{{platform}}</text>
    </view>
    <view class="info-row">
      <text class="muted">Theme / Lang</text>
      <text>{{theme}} · {{lang}}</text>
    </view>
  </view>

  <view class="card action-stack">
    <button class="btn" hover-class="pressed" bindtap="onAskAgent">Ask the agent</button>
    <button class="btn btn-secondary" hover-class="pressed" bindtap="onOpenWelcome">Custom header demo</button>
  </view>
</view>
