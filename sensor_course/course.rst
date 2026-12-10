Sensor Position Availability Evidence
======================================

The Boolean interface uses `forallb` and therefore returns true for both an
empty list and a non-empty list in which every sensor is ready.  The course
keeps that Boolean reading unchanged, but adds separate kernel-checked
evidence for member presence, a concrete failing position, and an unfinished
claim.

The shared generic model is loaded once.  Each following block has its own
case identifier, member list, readiness match, report, and certificates;
equal Boolean readings never share a member list or proof premises.

Generic evidence model
----------------------

.. coq::

   (* Sensor availability evidence for the Alectryon course.

   The Boolean check and the propositional observation are intentionally separate:
   [forallb] returns [true] for both a non-empty all-ready list and the empty
   list, while [Observation] additionally requires at least one member.
   *)

   Require Import Coq.Lists.List.
   Require Import Coq.Bool.Bool.
   Require Import Coq.Arith.PeanoNat.
   Require Import Coq.Strings.String.

   Import ListNotations.

   Module SensorEvidence.

   Definition Position := nat.
   Definition ReadyPredicate := Position -> bool.

   Definition all_ready_b (ready : ReadyPredicate) (positions : list Position) : bool :=
     forallb ready positions.

   Lemma all_ready_b_spec (ready : ReadyPredicate) (positions : list Position) :
     all_ready_b ready positions = true <->
     forall position, In position positions -> ready position = true.
   Proof.
     unfold all_ready_b.
     apply forallb_forall.
   Qed.

   Definition is_empty {A : Type} (items : list A) : bool :=
     match items with
     | [] => true
     | _ :: _ => false
     end.

   Definition has_members {A : Type} (items : list A) : bool :=
     negb (is_empty items).

   Lemma empty_all_ready (ready : ReadyPredicate) : all_ready_b ready [] = true.
   Proof. reflexivity. Qed.

   Lemma empty_shape_is_recognized :
     is_empty (@nil Position) = true /\ has_members (@nil Position) = false.
   Proof. simpl. intuition. Qed.

   (* A genuine entity observation needs both a non-empty collection and
      member-local readiness evidence. *)
   Definition Observation (ready : ReadyPredicate) (positions : list Position) : Prop :=
     positions <> [] /\
     forall position, In position positions -> ready position = true.

   Definition CanJoinNext (ready : ReadyPredicate) (positions : list Position) : Prop :=
     Observation ready positions.

   Lemma observation_of_all_ready (ready : ReadyPredicate) (positions : list Position)
     (nonempty : positions <> [])
     (all_true : all_ready_b ready positions = true) :
     Observation ready positions.
   Proof.
     split.
     - exact nonempty.
     - apply (all_ready_b_spec ready positions). exact all_true.
   Qed.

   Lemma can_join_next_of_all_ready (ready : ReadyPredicate) (positions : list Position)
     (nonempty : positions <> [])
     (all_true : all_ready_b ready positions = true) :
     CanJoinNext ready positions.
   Proof.
     exact (observation_of_all_ready ready positions nonempty all_true).
   Qed.

   Lemma empty_cannot_be_observation (ready : ReadyPredicate) :
     ~ Observation ready [].
   Proof.
     intros observation.
     exact (proj1 observation eq_refl).
   Qed.

   Record MemberEvidence (ready : ReadyPredicate)
       (positions : list Position) (position : Position) := {
     member_in : In position positions;
     member_ready : ready position = true
   }.

   Definition member_evidence_of_observation (ready : ReadyPredicate)
       (positions : list Position) (position : Position)
       (observation : Observation ready positions)
       (member_in : In position positions) :
     MemberEvidence ready positions position :=
     {| member_in := member_in;
        member_ready := proj2 observation position member_in |}.

   Definition member_evidence_of_reading (ready : ReadyPredicate)
       (positions : list Position) (position : Position)
       (member_in : In position positions)
       (ready_true : ready position = true) :
     MemberEvidence ready positions position :=
     {| member_in := member_in; member_ready := ready_true |}.

   Record MissingCondition (ready : ReadyPredicate)
       (positions : list Position) (position : Position) := {
     missing_in : In position positions;
     missing_ready_false : ready position = false
   }.

   Definition missing_condition_of_reading (ready : ReadyPredicate)
       (positions : list Position) (position : Position)
       (member_in : In position positions)
       (ready_false : ready position = false) :
     MissingCondition ready positions position :=
     {| missing_in := member_in; missing_ready_false := ready_false |}.

   Fixpoint first_failure (ready : ReadyPredicate)
       (positions : list Position) : option Position :=
     match positions with
     | [] => None
     | position :: rest =>
         match ready position with
         | true => first_failure ready rest
         | false => Some position
         end
     end.

   Lemma first_failure_sound (ready : ReadyPredicate)
       (positions : list Position) (position : Position)
       (found : first_failure ready positions = Some position) :
     In position positions /\ ready position = false.
   Proof.
     induction positions as [| head rest induction_hyp].
     - simpl in found. discriminate.
     - simpl in found.
       destruct (ready head) as [] eqn:ready_head.
       + apply induction_hyp in found as [member_in ready_false].
         split.
         { right. exact member_in. }
         { exact ready_false. }
       + injection found as position_eq.
         subst position.
         split.
         { left. reflexivity. }
         { exact ready_head. }
   Qed.

   Inductive CourseStatus :=
     | StatusEmpty
     | StatusAllPassed
     | StatusFailed (position : Position)
     | StatusPending (claim : Position).

   Record Report := {
     report_status : CourseStatus;
     report_positions : list Position;
     report_boolean : bool;
     report_first_failure : option Position;
     report_pending : option Position;
     report_member_count : nat
   }.

   Definition classify (ready : ReadyPredicate)
       (positions : list Position) (pending_claim : option Position) : Report :=
     let boolean_reading := all_ready_b ready positions in
     match pending_claim with
     | Some claim =>
         {| report_status := StatusPending claim;
            report_positions := positions;
            report_boolean := boolean_reading;
            report_first_failure := first_failure ready positions;
            report_pending := Some claim;
            report_member_count := List.length positions |}
     | None =>
         match first_failure ready positions with
         | Some position =>
             {| report_status := StatusFailed position;
                report_positions := positions;
                report_boolean := false;
                report_first_failure := Some position;
                report_pending := None;
                report_member_count := List.length positions |}
         | None =>
             match positions with
             | [] =>
                 {| report_status := StatusEmpty;
                    report_positions := [];
                    report_boolean := true;
                    report_first_failure := None;
                    report_pending := None;
                    report_member_count := 0 |}
             | _ :: _ =>
                 {| report_status := StatusAllPassed;
                    report_positions := positions;
                    report_boolean := boolean_reading;
                    report_first_failure := None;
                    report_pending := None;
                    report_member_count := List.length positions |}
             end
         end
     end.

   Definition bool_to_string (value : bool) : string :=
     match value with
     | true => "true"
     | false => "false"
     end.

   Definition decimal_digit_string (digit : nat) : string :=
     match digit with
     | 0 => "0"
     | 1 => "1"
     | 2 => "2"
     | 3 => "3"
     | 4 => "4"
     | 5 => "5"
     | 6 => "6"
     | 7 => "7"
     | 8 => "8"
     | 9 => "9"
     | _ => "?"
     end.

   Fixpoint nat_to_decimal_string_fuel (fuel value : nat) : string :=
     match fuel with
     | 0 => "?"
     | S remaining =>
         if Nat.eq_dec value 0 then "0"
         else
           let quotient := Nat.div value 10 in
           let remainder := Nat.modulo value 10 in
           if Nat.eq_dec quotient 0 then decimal_digit_string remainder
           else nat_to_decimal_string_fuel remaining quotient ++
                decimal_digit_string remainder
     end.

   Definition sensor_nat_to_string (value : nat) : string :=
     nat_to_decimal_string_fuel (S value) value.

   Fixpoint nat_list_to_string (positions : list nat) : string :=
     match positions with
     | [] => "empty"
     | first :: rest =>
         sensor_nat_to_string first ++
         match rest with
         | [] => ""
         | _ :: _ => "," ++ nat_list_to_string rest
         end
     end.

   Definition option_nat_to_string (value : option nat) : string :=
     match value with
     | None => "-"
     | Some position => sensor_nat_to_string position
     end.

   Definition status_to_string (status : CourseStatus) : string :=
     match status with
     | StatusEmpty => "EMPTY"
     | StatusAllPassed => "ALL_PASSED"
     | StatusFailed _ => "FAILED"
     | StatusPending _ => "PENDING"
     end.

   Definition report_line (case_id : string) (report : Report) : string :=
     "SENSOR_REPORT|" ++ case_id ++ "|" ++
     status_to_string (report_status report) ++
     "|bool=" ++ bool_to_string (report_boolean report) ++
     "|members=" ++ sensor_nat_to_string (report_member_count report) ++
     "|positions=" ++ nat_list_to_string (report_positions report) ++
     "|failure=" ++ option_nat_to_string (report_first_failure report) ++
     "|pending=" ++ option_nat_to_string (report_pending report).

   End SensorEvidence.

Empty input: the Boolean result remains true, while the report is EMPTY and
the proposition `Observation` is impossible.

.. coq::

   Import SensorEvidence.
   Module Case_0000.
     Definition case_id : string := "case-0000".
     Definition positions : list Position := [].
     Definition ready : Position -> bool := fun _ => true.
     Definition report : Report := classify ready positions None.
     Compute report_line case_id report.
     Definition boolean_reading_is_true :
         all_ready_b ready positions = true := empty_all_ready ready.
     Definition empty_shape_is_recognized : is_empty positions = true := eq_refl.
     Definition empty_is_not_an_observation : ~ Observation ready positions :=
       empty_cannot_be_observation ready.
   End Case_0000.

All-ready block A: three existing positions receive reusable observation and
next-stage evidence.

.. coq:: unfold

   Import SensorEvidence.
   Module Case_0001.
     Definition case_id : string := "case-0001".
     Definition positions : list Position := [0; 1; 2].
     Definition ready : Position -> bool := fun sensor_position =>
       match sensor_position with
       | 0 => true
       | 1 => true
       | 2 => true
       | _ => false
       end.
     Definition report : Report := classify ready positions None.
     Compute report_line case_id report.
     Definition member_check_0 : MemberEvidence ready positions 0 :=
       member_evidence_of_reading ready positions 0 (or_introl eq_refl) eq_refl.
     Check member_check_0.
     Definition member_check_1 : MemberEvidence ready positions 1 :=
       member_evidence_of_reading ready positions 1 (or_intror (or_introl eq_refl)) eq_refl.
     Check member_check_1.
     Definition member_check_2 : MemberEvidence ready positions 2 :=
       member_evidence_of_reading ready positions 2 (or_intror (or_intror (or_introl eq_refl))) eq_refl.
     Check member_check_2.
     Definition nonempty_positions : positions <> [] :=
       (fun equality => @List.nil_cons nat 0 [1; 2] (eq_sym equality)).
     Definition all_readings_are_true : all_ready_b ready positions = true := eq_refl.
     Definition observation_evidence : Observation ready positions :=
       observation_of_all_ready ready positions nonempty_positions all_readings_are_true.
     Definition next_stage_evidence : CanJoinNext ready positions :=
       can_join_next_of_all_ready ready positions nonempty_positions all_readings_are_true.
     Definition verify_member (sensor_position : Position)
         (member_in : In sensor_position positions) :
         MemberEvidence ready positions sensor_position :=
       member_evidence_of_observation ready positions sensor_position
         observation_evidence member_in.
     Definition first_member_evidence : MemberEvidence ready positions 0 :=
       verify_member 0 (or_introl eq_refl).
     Check first_member_evidence.
   End Case_0001.

All-ready block B: a different member list with the same Boolean true uses its
own membership proofs and next-stage certificate.

.. coq:: unfold

   Import SensorEvidence.
   Module Case_0004.
     Definition case_id : string := "case-0004".
     Definition positions : list Position := [20; 21].
     Definition ready : Position -> bool := fun sensor_position =>
       match sensor_position with
       | 20 => true
       | 21 => true
       | _ => false
       end.
     Definition report : Report := classify ready positions None.
     Compute report_line case_id report.
     Definition member_check_0 : MemberEvidence ready positions 20 :=
       member_evidence_of_reading ready positions 20 (or_introl eq_refl) eq_refl.
     Check member_check_0.
     Definition member_check_1 : MemberEvidence ready positions 21 :=
       member_evidence_of_reading ready positions 21 (or_intror (or_introl eq_refl)) eq_refl.
     Check member_check_1.
     Definition nonempty_positions : positions <> [] :=
       (fun equality => @List.nil_cons nat 20 [21] (eq_sym equality)).
     Definition all_readings_are_true : all_ready_b ready positions = true := eq_refl.
     Definition observation_evidence : Observation ready positions :=
       observation_of_all_ready ready positions nonempty_positions all_readings_are_true.
     Definition next_stage_evidence : CanJoinNext ready positions :=
       can_join_next_of_all_ready ready positions nonempty_positions all_readings_are_true.
     Definition verify_member (sensor_position : Position)
         (member_in : In sensor_position positions) :
         MemberEvidence ready positions sensor_position :=
       member_evidence_of_observation ready positions sensor_position
         observation_evidence member_in.
     Definition first_member_evidence : MemberEvidence ready positions 20 :=
       verify_member 20 (or_introl eq_refl).
     Check first_member_evidence.
   End Case_0004.

Invalid input: the report names the actual existing position whose reading
is false and produces a `MissingCondition` certificate.

.. coq:: unfold

   Import SensorEvidence.
   Module Case_0002.
     Definition case_id : string := "case-0002".
     Definition positions : list Position := [10; 11; 12].
     Definition ready : Position -> bool := fun sensor_position =>
       match sensor_position with
       | 10 => true
       | 11 => false
       | 12 => true
       | _ => false
       end.
     Definition report : Report := classify ready positions None.
     Compute report_line case_id report.
     Definition member_check_0 : MemberEvidence ready positions 10 :=
       member_evidence_of_reading ready positions 10 (or_introl eq_refl) eq_refl.
     Check member_check_0.
     Definition member_check_1 : MissingCondition ready positions 11 :=
       missing_condition_of_reading ready positions 11 (or_intror (or_introl eq_refl)) eq_refl.
     Check member_check_1.
     Definition member_check_2 : MemberEvidence ready positions 12 :=
       member_evidence_of_reading ready positions 12 (or_intror (or_intror (or_introl eq_refl))) eq_refl.
     Check member_check_2.
     Definition failure_position : Position := 11.
     Definition failure_membership : In failure_position positions :=
       or_intror (or_introl eq_refl).
     Definition failure_reading_is_false : ready failure_position = false := eq_refl.
     Definition failure_evidence : MissingCondition ready positions failure_position :=
       missing_condition_of_reading ready positions failure_position
         failure_membership failure_reading_is_false.
     Check failure_evidence.
   End Case_0002.

Pending claim: other paragraphs remain fully checked; this member's evidence
declaration is explicitly left admitted and can be reopened independently.

.. coq:: unfold

   Import SensorEvidence.
   Module Case_0003.
     Definition case_id : string := "case-0003".
     Definition positions : list Position := [3; 7].
     Definition ready : Position -> bool := fun sensor_position =>
       match sensor_position with
       | 3 => true
       | 7 => true
       | _ => false
       end.
     Definition report : Report := classify ready positions (Some 7).
     Compute report_line case_id report.
     Definition member_check_0 : MemberEvidence ready positions 3 :=
       member_evidence_of_reading ready positions 3 (or_introl eq_refl) eq_refl.
     Check member_check_0.
     Definition member_check_1 : MemberEvidence ready positions 7 :=
       member_evidence_of_reading ready positions 7 (or_intror (or_introl eq_refl)) eq_refl.
     Check member_check_1.
     Definition pending_claim : Position := 7.
     Definition pending_membership : In pending_claim positions :=
       or_intror (or_introl eq_refl).
     Definition pending_reading_is_true : ready pending_claim = true := eq_refl.
     Lemma pending_member_evidence :
       MemberEvidence ready positions pending_claim.
     Proof.
       (* The member reading is known, but this evidence declaration remains open. *)
       Admitted.
     Check pending_member_evidence.
   End Case_0003.

The deterministic 200-case batch is reproduced by `python -m sensor_course build`.
Its extracted reports and Alectryon annotations are written under
`sensor_course/build`.
