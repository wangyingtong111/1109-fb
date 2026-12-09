(*|
====================================
计数练习：二进制计数与自然数读回
====================================

机器侧用一份任意长度的二进制记录来计数，课程侧用 Coq 的自然数 ``nat``
观察同一份计数。本节的结论是：无论记录多长，二进制计数的每一步、以及两路
计数合成后再继续计量的结果，都与自然数侧的计量记录一致；复查工作量只随
二进制记录的长度增长，不需要按记录能表示的最大数枚举样点。

本页的构建方式::

   alectryon binary_counting.v
       # Coq+reST → HTML; produces ‘binary_counting.html’
   alectryon --frontend coq --backend json binary_counting.v
       # Coq → JSON recording; produces ‘binary_counting.v.io.json’

.. coq::
|*)

From Coq Require Import Lia.

(*|
任意长度的二进制记录
====================

``BZ`` 是零；``B0 b`` 在记录末尾添一个 ``0``（值翻倍）；``B1 b`` 添一个
``1``（值翻倍再加一）。``to_nat`` 是课程的自然数读回口。

.. coq::
|*)

Inductive bin : Type :=
| BZ : bin
| B0 : bin -> bin
| B1 : bin -> bin.

Fixpoint to_nat (b : bin) : nat :=
  match b with
  | BZ => 0
  | B0 b' => 2 * to_nat b'
  | B1 b' => S (2 * to_nat b')
  end.

(*|
单路延续一次计数由 ``incr`` 完成：末位是 ``0`` 就改成 ``1``；末位是 ``1``
就把这一位改成 ``0`` 并向前进位。``of_nat`` 从零出发反复 ``incr``，把自然数
编成二进制记录，方便书写样例。

.. coq::
|*)

Fixpoint incr (b : bin) : bin :=
  match b with
  | BZ => B1 BZ
  | B0 b' => B1 b'
  | B1 b' => B0 (incr b')
  end.

Fixpoint of_nat (n : nat) : bin :=
  match n with
  | 0 => BZ
  | S n' => incr (of_nat n')
  end.

(*|
旧讲义：只靠直接求值
====================

在不需要进位的样例上，两种数量直接求值就相同，所以旧讲义把同一种验证
（``reflexivity``）用在所有输入上：

.. coq::
|*)

Example sample_no_carry_2 : to_nat (incr (of_nat 2)) = 3 := eq_refl.
Example sample_no_carry_4 : to_nat (incr (of_nat 4)) = 5 := eq_refl.

(*|
换成二百五十五继续数，具体输入的求值仍然给出正确答案：

.. coq::
|*)

Compute to_nat (incr (of_nat 255)).

(*|
但通用目标里两种数量的关系并没有被这些样例证实。仅在某个指定位宽举出一次
正确进位（比如 8 位下的 127 + 1）也不够：

.. coq::
|*)

Example one_carry_witness_8bit :
  to_nat (incr (of_nat 127)) = 128 := eq_refl.

(*|
下面这个接受任意长度二进制输入的候选声明，只靠求值过不了内核——``b`` 是
任意长度的记录，无法枚举穷尽。保留它未完成的状态，供课堂查看：

.. coq:: unfold
|*)

Lemma incr_ok_by_eval : forall b, to_nat (incr b) = S (to_nat b).
Proof.
  intros b.
  (* 卡在这里：任意长度的 b 不能靠逐一枚举输入来验证 *)
Abort.

(*|
通用结论：按记录结构归纳
========================

对记录的结构（也就是记录的长度）归纳，而不是对它能表示的最大数枚举，
就能得到可复用的通用结论。单路延续一次计数：

.. coq::
|*)

Lemma incr_ok : forall b, to_nat (incr b) = S (to_nat b).
Proof.
  induction b as [| b IH | b IH]; cbn.
  - reflexivity.
  - reflexivity.
  - rewrite IH. lia.
Qed.

(*|
两路以二进制计数合成（``add``，进位用 ``incr`` 表示）后继续计量，结果与
自然数侧的计量记录一致：

.. coq::
|*)

Fixpoint add (a b : bin) : bin :=
  match a, b with
  | BZ, _ => b
  | _, BZ => a
  | B0 a', B0 b' => B0 (add a' b')
  | B0 a', B1 b' => B1 (add a' b')
  | B1 a', B0 b' => B1 (add a' b')
  | B1 a', B1 b' => B0 (incr (add a' b'))
  end.

Lemma add_ok : forall a b, to_nat (add a b) = to_nat a + to_nat b.
Proof.
  intros a b; revert b.
  induction a as [| a IH | a IH]; intros [| b | b]; cbn;
    repeat (rewrite incr_ok || rewrite IH); lia.
Qed.

Lemma count_merge_ok : forall a b,
    to_nat (incr (add a b)) = S (to_nat a + to_nat b).
Proof.
  intros a b. rewrite incr_ok, add_ok. reflexivity.
Qed.

(*|
自然数读回与编码互相对应，同一份结论可以在课程里反复引用：

.. coq::
|*)

Lemma of_nat_ok : forall n, to_nat (of_nat n) = n.
Proof.
  induction n as [| n IH]; cbn.
  - reflexivity.
  - rewrite incr_ok, IH. reflexivity.
Qed.

(*|
零、很长的连续进位、没有进位，都落在这些通用结论的范围内：

.. coq::
|*)

Example count_from_zero : to_nat (incr (of_nat 0)) = 1 := eq_refl.
Example count_no_carry : to_nat (incr (of_nat 8)) = 9 := eq_refl.
Example count_long_carry : to_nat (incr (of_nat 255)) = 256 := eq_refl.
Example count_longer_carry :
  to_nat (incr (of_nat 4095)) = 4096 := eq_refl.
Example merge_then_count :
  to_nat (incr (add (of_nat 255) (of_nat 1))) = 257 := eq_refl.

(*|
固定宽度演示（会回卷）
======================

下面这条记录属于**固定宽度**：``incrw w`` 只保留 ``w`` 位，超出宽度的进位
被丢弃，计数回卷到零。实际用固定宽度演示时，原有的回卷仍会发生；回放能
看出这条记录属于固定宽度，不能拿它断言任意长度的计数结果。

.. coq::
|*)

Fixpoint incrw (w : nat) (b : bin) : bin :=
  match w with
  | 0 => BZ
  | S w' =>
    match b with
    | BZ => B1 BZ
    | B0 b' => B1 b'
    | B1 b' => B0 (incrw w' b')
    end
  end.

Example wraparound_8bit : to_nat (incrw 8 (of_nat 255)) = 0 := eq_refl.

(*|
对照任意长度的同一输入，读回是 256 而不是 0：

.. coq::
|*)

Example no_wraparound_general :
  to_nat (incr (of_nat 255)) = 256 := eq_refl.
