<view class="welcome-page">
  <view class="hero">
    <view class="hero-bar">
      <button class="hero-back" hover-class="pressed" bindtap="onBack">Back</button>
    </view>
    <text class="hero-title">{{title}}</text>
    <text class="hero-sub">Custom navigation bar with full-bleed header that stays clear of the shell capsule.</text>
  </view>
  <view class="welcome-body">
    <view class="card">
      <text class="section-title">Capsule-safe layout</text>
      <text class="muted">
        Pages with navigationStyle set to custom use --cc-safe-top and --cc-actions-* CSS variables
        so interactive controls never overlap the shell capsule.
      </text>
    </view>
  </view>
</view>
