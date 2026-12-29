;; Two equal-sized, contiguous RGBA blocks. No host imports. Return total
;; changed pixels and a half-open bounding box (left, top, right, bottom).
(module
  (memory (export "memory") 4 4)

  ;; Collapse 16 comparisons to one bit per pixel. Signed narrowing preserves
  ;; the all-ones (equal) or zero (different) values of each 32-bit lane.
  (func $mask (param $p i32) (result i32)
    (i32.xor (i32.const 65535)
      (i8x16.bitmask (i8x16.narrow_i16x8_s
        (i16x8.narrow_i32x4_s
          (i32x4.eq (v128.load (local.get $p)) (v128.load offset=131072 (local.get $p)))
          (i32x4.eq (v128.load offset=16 (local.get $p)) (v128.load offset=131088 (local.get $p))))
        (i16x8.narrow_i32x4_s
          (i32x4.eq (v128.load offset=32 (local.get $p)) (v128.load offset=131104 (local.get $p)))
          (i32x4.eq (v128.load offset=48 (local.get $p)) (v128.load offset=131120 (local.get $p))))))))

  (func (export "block") (param $width i32) (param $rows i32) (result i32 i32 i32 i32 i32)
    (local $vertical i32) (local $p i32) (local $x i32) (local $y i32) (local $n i32)
    (local $left i32) (local $top i32) (local $right i32) (local $bottom i32)
    (local $step i32) (local $first i32) (local $end i32) (local $bits i32)
    ;; Use division to validate block size without overflowing width * rows.
    (if (i32.or (i32.eqz (local.get $width)) (i32.eqz (local.get $rows))) (then unreachable))
    (if (i32.gt_u (local.get $rows) (i32.div_u (i32.const 32768) (local.get $width))) (then unreachable))
    ;; A one-pixel column is contiguous. Scan it as one line, then transpose.
    (if (local.tee $vertical (i32.eq (local.get $width) (i32.const 1))) (then
      (local.set $width (local.get $rows))
      (local.set $rows (i32.const 1))))
    (local.set $left (local.get $width))
    (local.set $top (local.get $rows))
    (loop $lines
      (local.set $x (i32.const 0))
      (local.set $end (i32.const 0))
      (block $tail
        (loop $groups
          (br_if $tail (i32.gt_u (i32.add (local.get $x) (i32.const 16)) (local.get $width)))
          ;; Merge two masks when a full 32-pixel group fits on this line.
          (local.set $step (i32.const 16))
          (local.set $bits (call $mask (local.get $p)))
          (if (i32.le_u (i32.add (local.get $x) (i32.const 32)) (local.get $width)) (then
            (local.set $step (i32.const 32))
            (local.set $bits (i32.or (local.get $bits)
              (i32.shl (call $mask (i32.add (local.get $p) (i32.const 64))) (i32.const 16))))))
          (if (local.get $bits) (then
            (if (i32.eqz (local.get $end)) (then
              (local.set $first (i32.add (local.get $x) (i32.ctz (local.get $bits))))))
            (local.set $end (i32.add (local.get $x)
              (i32.sub (i32.const 32) (i32.clz (local.get $bits)))))
            (local.set $n (i32.add (local.get $n) (i32.popcnt (local.get $bits))))))
          (local.set $x (i32.add (local.get $x) (local.get $step)))
          (local.set $p (i32.add (local.get $p) (i32.shl (local.get $step) (i32.const 2))))
          (br $groups)))
      (block $done
        (loop $rest
          (br_if $done (i32.ge_u (local.get $x) (local.get $width)))
          (if (i32.ne (i32.load (local.get $p)) (i32.load offset=131072 (local.get $p)))
            (then
              (if (i32.eqz (local.get $end)) (then (local.set $first (local.get $x))))
              (local.set $end (i32.add (local.get $x) (i32.const 1)))
              (local.set $n (i32.add (local.get $n) (i32.const 1)))))
          (local.set $x (i32.add (local.get $x) (i32.const 1)))
          (local.set $p (i32.add (local.get $p) (i32.const 4)))
          (br $rest)))
      (if (local.get $end) (then
        (if (i32.lt_u (local.get $first) (local.get $left)) (then (local.set $left (local.get $first))))
        (if (i32.gt_u (local.get $end) (local.get $right)) (then (local.set $right (local.get $end))))
        (if (i32.eqz (local.get $bottom)) (then (local.set $top (local.get $y))))
        (local.set $bottom (i32.add (local.get $y) (i32.const 1)))))
      (br_if $lines (i32.lt_u (local.tee $y (i32.add (local.get $y) (i32.const 1))) (local.get $rows))))
    (if (local.get $vertical) (then (return
      (local.get $n) (local.get $top) (local.get $left) (local.get $bottom) (local.get $right))))
    (local.get $n) (local.get $left) (local.get $top) (local.get $right) (local.get $bottom)))
