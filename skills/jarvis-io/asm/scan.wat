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
    (local.get $count))

  ;; Locate one requested boundary, starting just after the last one found.
  ;; Success: byte immediately following the nth LF. On a short block return
  ;; the negative count still needed in the next block, never a partial row.
  (func (export "findLF") (param $at i32) (param $end i32) (param $need i32) (result i32)
    (local $bits i32) (local $hits i32) (local $lf v128)
    (if (i32.or (i32.le_s (local.get $need) (i32.const 0))
                (i32.or (i32.gt_u (local.get $at) (local.get $end))
                        (i32.gt_u (local.get $end) (i32.const 262144))))
      (then unreachable))
    (local.set $lf (i8x16.splat (i32.const 10)))
    ;; A 64-byte block cannot contain the requested newline when we still
    ;; need more than 64. Count four independent masks without a lane search.
    (block $near
      (loop $groups
        (br_if $near (i32.or (i32.le_u (local.get $need) (i32.const 64))
                             (i32.gt_u (i32.add (local.get $at) (i32.const 64)) (local.get $end))))
        (local.set $hits
          (i32.add
            (i32.add
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load (local.get $at)) (local.get $lf))))
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load offset=16 (local.get $at)) (local.get $lf)))))
            (i32.add
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load offset=32 (local.get $at)) (local.get $lf))))
              (i32.popcnt (i8x16.bitmask (i8x16.eq (v128.load offset=48 (local.get $at)) (local.get $lf)))))))
        (local.set $need (i32.sub (local.get $need) (local.get $hits)))
        (local.set $at (i32.add (local.get $at) (i32.const 64)))
        (br $groups)))
    (block $tail
      (loop $vectors
        (br_if $tail (i32.gt_u (i32.add (local.get $at) (i32.const 16)) (local.get $end)))
        (local.set $bits (i8x16.bitmask (i8x16.eq (v128.load (local.get $at)) (local.get $lf))))
        (local.set $hits (i32.popcnt (local.get $bits)))
        (if (i32.ge_u (local.get $hits) (local.get $need))
          (then
            (block $located
              (loop $skip
                (br_if $located (i32.eq (local.get $need) (i32.const 1)))
                (local.set $bits (i32.and (local.get $bits) (i32.sub (local.get $bits) (i32.const 1))))
                (local.set $need (i32.sub (local.get $need) (i32.const 1)))
                (br $skip)))
            (return (i32.add (local.get $at) (i32.add (i32.ctz (local.get $bits)) (i32.const 1))))))
        (local.set $need (i32.sub (local.get $need) (local.get $hits)))
        (local.set $at (i32.add (local.get $at) (i32.const 16)))
        (br $vectors)))
    (block $done
      (loop $bytes
        (br_if $done (i32.ge_u (local.get $at) (local.get $end)))
        (local.set $need (i32.sub (local.get $need)
          (i32.eq (i32.load8_u (local.get $at)) (i32.const 10))))
        (local.set $at (i32.add (local.get $at) (i32.const 1)))
        (if (i32.eqz (local.get $need)) (then (return (local.get $at))))
        (br $bytes)))
    (i32.sub (i32.const 0) (local.get $need))))
