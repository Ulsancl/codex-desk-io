;; One row of packed RGBA pixels. Return changed count, first x, exclusive end x.
;; Pure WebAssembly SIMD, no host imports or capabilities.
(module
  (memory (export "memory") 4 4)
  (func (export "row") (param $start i32) (param $width i32) (result i32 i32 i32)
    (local $p i32) (local $x i32) (local $n i32)
    (local $first i32) (local $end i32) (local $bits i32)
    (if (i32.or (i32.gt_u (local.get $start) (i32.const 32768))
                (i32.gt_u (local.get $width) (i32.sub (i32.const 32768) (local.get $start))))
      (then unreachable))
    (local.set $p (i32.shl (local.get $start) (i32.const 2)))
    (local.set $first (local.get $width))
    (block $tail
      (loop $groups
        (br_if $tail (i32.gt_u (i32.add (local.get $x) (i32.const 4)) (local.get $width)))
        (local.set $bits (i32x4.bitmask (i32x4.ne
          (v128.load (local.get $p))
          (v128.load offset=131072 (local.get $p)))))
        (if (local.get $bits) (then
          (if (i32.eqz (local.get $n)) (then
            (local.set $first (i32.add (local.get $x) (i32.ctz (local.get $bits))))))
          (local.set $end (i32.add (local.get $x)
            (i32.sub (i32.const 32) (i32.clz (local.get $bits)))))
          (local.set $n (i32.add (local.get $n) (i32.popcnt (local.get $bits))))))
        (local.set $x (i32.add (local.get $x) (i32.const 4)))
        (local.set $p (i32.add (local.get $p) (i32.const 16)))
        (br $groups)))
    (block $done
      (loop $rest
        (br_if $done (i32.ge_u (local.get $x) (local.get $width)))
        (if (i32.ne (i32.load (local.get $p)) (i32.load offset=131072 (local.get $p)))
          (then
            (if (i32.eqz (local.get $n)) (then (local.set $first (local.get $x))))
            (local.set $end (i32.add (local.get $x) (i32.const 1)))
            (local.set $n (i32.add (local.get $n) (i32.const 1)))))
        (local.set $x (i32.add (local.get $x) (i32.const 1)))
        (local.set $p (i32.add (local.get $p) (i32.const 4)))
        (br $rest)))
    (local.get $n) (local.get $first) (local.get $end)))
