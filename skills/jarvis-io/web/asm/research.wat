;; UTF-16LE, all arguments and return positions in bytes. Host writes one
;; source at 0 (at most 2 MiB), then a nonempty literal (at most 512 bytes).
(module
  (memory (export "memory") 33 33)

  ;; Verify candidates without reading beyond either string, even at EOF.
  (func $same (param $p i32) (param $q i32) (param $len i32) (result i32)
    (block $tail
      (loop $wide
        (br_if $tail (i32.lt_u (local.get $len) (i32.const 16)))
        (if (v128.any_true (v128.xor (v128.load (local.get $p)) (v128.load (local.get $q))))
          (then (return (i32.const 0))))
        (local.set $p (i32.add (local.get $p) (i32.const 16)))
        (local.set $q (i32.add (local.get $q) (i32.const 16)))
        (local.set $len (i32.sub (local.get $len) (i32.const 16)))
        (br $wide)))
    (block $end
      (loop $single
        (br_if $end (i32.eqz (local.get $len)))
        (if (i32.ne (i32.load16_u (local.get $p)) (i32.load16_u (local.get $q)))
          (then (return (i32.const 0))))
        (local.set $p (i32.add (local.get $p) (i32.const 2)))
        (local.set $q (i32.add (local.get $q) (i32.const 2)))
        (local.set $len (i32.sub (local.get $len) (i32.const 2)))
        (br $single)))
    (i32.const 1))

  ;; q is both end of text and start of the literal. Eight possible starts
  ;; per block. Intersect first and last lanes before doing any full compare.
  (func (export "find") (param $p i32) (param $q i32) (param $len i32) (result i32)
    (local $last i32) (local $stop i32) (local $mask i32) (local $hit i32)
    (local $a v128) (local $b v128)
    (local.set $last (i32.sub (local.get $len) (i32.const 2)))
    (local.set $stop (i32.sub (local.get $q) (local.get $last)))
    (local.set $a (v128.load16_splat (local.get $q)))
    (local.set $b (v128.load16_splat (i32.add (local.get $q) (local.get $last))))
    (block $tail
      (loop $wide
        ;; Most blocks have no candidates. Test four blocks together when
        ;; enough text remains. Only skip them when every lane failed.
        (if (i32.le_s (i32.add (local.get $p) (i32.const 64)) (local.get $stop))
          (then
            (if (i32.eqz (v128.any_true (v128.or
              (v128.or
                (v128.and
                  (i16x8.eq (v128.load (local.get $p)) (local.get $a))
                  (i16x8.eq (v128.load (i32.add (local.get $p) (local.get $last))) (local.get $b)))
                (v128.and
                  (i16x8.eq (v128.load offset=16 (local.get $p)) (local.get $a))
                  (i16x8.eq (v128.load offset=16 (i32.add (local.get $p) (local.get $last))) (local.get $b))))
              (v128.or
                (v128.and
                  (i16x8.eq (v128.load offset=32 (local.get $p)) (local.get $a))
                  (i16x8.eq (v128.load offset=32 (i32.add (local.get $p) (local.get $last))) (local.get $b)))
                (v128.and
                  (i16x8.eq (v128.load offset=48 (local.get $p)) (local.get $a))
                  (i16x8.eq (v128.load offset=48 (i32.add (local.get $p) (local.get $last))) (local.get $b)))))))
              (then
                (local.set $p (i32.add (local.get $p) (i32.const 64)))
                (br $wide)))))
        (br_if $tail (i32.gt_s (i32.add (local.get $p) (i32.const 16)) (local.get $stop)))
        ;; Each surviving 16-bit lane sets two adjacent bits. The trailing
        ;; zero count is thus the byte offset, even on overlapping matches.
        (local.set $mask (i8x16.bitmask (v128.and
          (i16x8.eq (v128.load (local.get $p)) (local.get $a))
          (i16x8.eq (v128.load (i32.add (local.get $p) (local.get $last))) (local.get $b)))))
        (if (local.get $mask) (then
          (local.set $mask (i32.and (local.get $mask) (i32.const 0x5555)))
          (loop $candidates
            (local.set $hit (i32.add (local.get $p) (i32.ctz (local.get $mask))))
            (if (call $same (local.get $hit) (local.get $q) (local.get $len))
              (then (return (local.get $hit))))
            (local.set $mask (i32.and (local.get $mask) (i32.sub (local.get $mask) (i32.const 1))))
            (br_if $candidates (local.get $mask)))))
        (local.set $p (i32.add (local.get $p) (i32.const 16)))
        (br $wide)))
    (block $end
      (loop $single
        (br_if $end (i32.ge_s (local.get $p) (local.get $stop)))
        (if (call $same (local.get $p) (local.get $q) (local.get $len))
          (then (return (local.get $p))))
        (local.set $p (i32.add (local.get $p) (i32.const 2)))
        (br $single)))
    (i32.const -1))

  ;; Sorted hit positions divide the text into nonoverlapping ranges.
  (func (export "lines") (param $p i32) (param $end i32) (result i32)
    (local $n i32) (local $lf v128)
    (local.set $lf (i16x8.splat (i32.const 10)))
    (block $tail
      (loop $wide
        (br_if $tail (i32.gt_u (i32.add (local.get $p) (i32.const 16)) (local.get $end)))
        (local.set $n (i32.add (local.get $n)
          (i32.popcnt (i8x16.bitmask (i16x8.eq (v128.load (local.get $p)) (local.get $lf))))))
        (local.set $p (i32.add (local.get $p) (i32.const 16)))
        (br $wide)))
    (local.set $n (i32.shr_u (local.get $n) (i32.const 1)))
    (block $done
      (loop $single
        (br_if $done (i32.ge_u (local.get $p) (local.get $end)))
        (local.set $n (i32.add (local.get $n)
          (i32.eq (i32.load16_u (local.get $p)) (i32.const 10))))
        (local.set $p (i32.add (local.get $p) (i32.const 2)))
        (br $single)))
    (local.get $n)))
