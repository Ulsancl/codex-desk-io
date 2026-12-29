;; Count LF bytes in the first n bytes of a reusable 256 KiB staging area.
;; The host guarantees 0 <= n <= 262144. No imports, memory growth or stores.
(module
  (memory (export "memory") 4 4)
  (func (export "countLF") (param $n i32) (result i32)
    (local $p i32) (local $count i32) (local $lf v128)
    (local.set $lf (i8x16.splat (i32.const 10)))
    ;; Count four independent comparison masks per loop iteration.
    (block $tail
      (loop $vectors
        (br_if $tail (i32.gt_u (i32.add (local.get $p) (i32.const 64)) (local.get $n)))
        (local.set $count (i32.add (local.get $count)
          (i32.add
            (i32.add
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load (local.get $p)) (local.get $lf))))
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load offset=16 (local.get $p)) (local.get $lf)))))
            (i32.add
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load offset=32 (local.get $p)) (local.get $lf))))
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load offset=48 (local.get $p)) (local.get $lf))))))))
        (local.set $p (i32.add (local.get $p) (i32.const 64)))
        (br $vectors)))
    ;; Never inspect stale bytes after a short read.
    (block $done
      (loop $bytes
        (br_if $done (i32.ge_u (local.get $p) (local.get $n)))
        (local.set $count (i32.add (local.get $count)
          (i32.eq (i32.load8_u (local.get $p)) (i32.const 10))))
        (local.set $p (i32.add (local.get $p) (i32.const 1)))
        (br $bytes)))
    (local.get $count)))
