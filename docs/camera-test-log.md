# Camera Test Log

Record of camera testing experiments and results.

> These entries use the old camera numbers: 2 and 3 here are today's cameras 1 (NET_NEAR_LEFT) and
> 2 (NET_NEAR_RIGHT). They were made with the legacy C app.

## Settings Tests

| Date | Camera(s) | Resolution | FPS | Exposure (us) | Gain | Bitrate (kbps) | Result |
|------|-----------|------------|-----|---------------|------|----------------|--------|
| - | all | 1280x800 | 120 | 2000 | 15 | 2000 | Camera does not run |
| - | all | 1280x720 | 120 | 2000 | 15 | 2000 | Works but choppy |
| - | all | 1280x720 | 90 | 1500 | 1 | 2000 | Best brightness for indoor court with outside lighting |

## Positioning Tests

| Date | Camera(s) | Position Tested | FOV | Notes |
|------|-----------|-----------------|-----|-------|
| - | 2, 3 (NET_NEAR_LEFT, NET_NEAR_RIGHT) | 1.45m outside baseline (X), 11cm from net (Z), 1m height | 90 | Required position to capture video, but interferes with play |
| - | 2, 3 (NET_NEAR_LEFT, NET_NEAR_RIGHT) | At Net post (1.05m outside baseline), 1m height | 90 | Net post is 1.05m from baseline - doesn't interfere with play but FOV needs to be increased (how much fov need to be tested in godot simulation) |

## Detailed Notes

### NET_NEAR_LEFT / NET_NEAR_RIGHT Positioning

- Current FOV: 90 degrees
- Required position for adequate coverage: 1.45m outside baseline along X axis, 11cm from net along Z axis
- Problem: This position interferes with play
- Net post location: 1.05m outside baseline (closer to court than ideal)
- Solution needed: Increase FOV of net cameras to compensate for closer mounting position on net post

**Next steps:**
- Test wider FOV (100-120 degrees) with cameras mounted on net posts
- Verify coverage of sidelines and service box at new position
