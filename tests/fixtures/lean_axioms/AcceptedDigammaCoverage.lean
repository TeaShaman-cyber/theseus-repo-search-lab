import Lean
import TheseusDigamma.Curvature
import TheseusDigamma.Remainder

/-! Observe theorem kind and axiom closure on exact accepted declarations. -/

open Lean Elab Command in
run_cmd do
  let env ← getEnv
  for n in [`H50.curvature_cubic_majorant_summable,
            `H50.curvature_cubic_partial_le_nine,
            `H50.curvature_cubic_shifted_partial_le_three,
            `H50.curvature_cubic_tail8_partial_le_three_over_49,
            `H50.curvature_full_q_split8,
            `H50.curvature_head8_gt_six_over_49,
            `H50.curvature_q_series_uniform_nonneg,
            `H50.curvature_q_tail8_finite_lower,
            `H50.curvature_q_tail8_summable,
            `H50.curvature_q_tail8_tsum_lower,
            `H50.curvature_q_two_tail8_lower,
            `H50.curvature_source_neg_r_hasDerivAt_q,
            `H50.curvature_source_neg_r_tsum_hasDerivAt_q,
            `H50.curvature_source_q_abs_le_majorant,
            `H50.curvature_source_q_abs_summable,
            `H50.curvature_source_q_tail8_abs_majorant,
            `H50.curvature_source_r_abs_le_majorant,
            `H50.curvature_square_majorant_summable,
            `H50.digamma_left_sign64_of_constants,
            `H50.digamma_left_sign64_of_gamma_only,
            `H50.digamma_left_sign64_unconditional,
            `H50.digamma_left_sign_of_finite_bounds,
            `H50.digamma_right_sign64_of_constants,
            `H50.digamma_right_sign64_of_gamma_only,
            `H50.digamma_right_sign64_unconditional,
            `H50.digamma_right_sign_of_finite_bounds,
            `H50.digamma_source_finite_tail_bound,
            `H50.digamma_source_infinite_tail_bound,
            `H50.digamma_source_prefix_tail_split,
            `H50.digamma_source_tail_summable,
            `H50.digamma_source_term_hasDerivAt,
            `H50.digamma_source_term_le_majorant,
            `H50.digamma_source_term_nonneg,
            `H50.digamma_source_tsum_hasDerivAt_first,
            `H50.digamma_term_decompose,
            `H50.digamma_term_ge_telescoping_base,
            `H50.digamma_term_le_majorant,
            `H50.digamma_term_le_telescoping,
            `H50.digamma_term_nonneg,
            `H50.finite_source_eighth_eight_left,
            `H50.finite_source_eighth_eight_right,
            `H50.finite_source_fifth_eight_left,
            `H50.finite_source_fifth_eight_right,
            `H50.finite_source_fourth_eight_left,
            `H50.finite_source_fourth_eight_right,
            `H50.finite_source_prefix_eight_left,
            `H50.finite_source_prefix_eight_right,
            `H50.finite_source_prefix_sixteen_left,
            `H50.finite_source_prefix_sixteen_right,
            `H50.finite_source_prefix_sixtyfour_left,
            `H50.finite_source_prefix_sixtyfour_right,
            `H50.finite_source_prefix_thirtytwo_left,
            `H50.finite_source_prefix_thirtytwo_right,
            `H50.finite_source_second_eight_left,
            `H50.finite_source_second_eight_right,
            `H50.finite_source_seventh_eight_left,
            `H50.finite_source_seventh_eight_right,
            `H50.finite_source_sixth_eight_left,
            `H50.finite_source_sixth_eight_right,
            `H50.finite_source_third_eight_left,
            `H50.finite_source_third_eight_right,
            `H50.gamma_lower_from_h1024,
            `H50.gamma_original_interval,
            `H50.gamma_upper_from_h1024,
            `H50.harmonic1024_rational_interval,
            `H50.hasDerivAt_log_norm_complex_of_nonzero,
            `H50.log1024_eq_ten_logtwo,
            `H50.log_pi_lower_short,
            `H50.log_pi_upper_short,
            `H50.lowerBound_upper_endpoint_gt_lipschitz_loss,
            `H50.lowerBound_upper_endpoint_pos,
            `H50.middle_first_poly_neg,
            `H50.mu_twice_ordinate_identity,
            `H50.nonnegative_mu_zero_in_corridor,
            `H50.nonnegative_mu_zero_in_corridor_of_digamma_signs,
            `H50.nonnegative_mu_zero_in_corridor_unconditional,
            `H50.q_bin_negative_lower,
            `H50.q_bin_positive_lower,
            `H50.q_small_lower_one_over_21,
            `H50.rational_f_hasDerivAt_r,
            `H50.rational_f_second_derivative_eq_neg_q,
            `H50.rational_q_abs_le_six_recip_cube,
            `H50.rational_r_abs_le_recip_sq,
            `H50.rational_r_hasDerivAt_neg_q,
            `H50.real_digamma_vertical_hasDerivAt_first,
            `H50.real_digamma_vertical_hasSecondDeriv,
            `H50.recip_cube_le_telescoping,
            `H50.recip_sq_le_telescoping,
            `H50.small_second_poly_pos,
            `H50.sourceDigammaFirst_hasDerivAt_second,
            `H50.sourceDigammaFormula_eq_real_digamma,
            `H50.sourceDigammaFormula_hasDerivAt_first,
            `H50.sourceDigammaFormula_hasSecondDeriv,
            `H50.source_finite_block_split,
            `H50.source_prefix64_tail_split,
            `H50.source_prefix_split_eight_eight,
            `H50.source_prefix_split_sixteen_eight_eight,
            `H50.source_prefix_split_thirtytwo_four_eights,
            `H50.source_tail64_base_lower,
            `H50.source_tail64_finite_upper,
            `H50.source_tail64_first8_right,
            `H50.source_tail64_infinite_right_lower,
            `H50.source_tail64_infinite_upper,
            `H50.source_tail64_summable,
            `H50.symmetric_digamma_H50_of_nonnegative_mu_zero,
            `H50.symmetric_digamma_height_transfer_of_nonnegative_mu_zero,
            `H50.symmetric_real_digamma_deriv_midpoint_zero,
            `H50.symmetric_real_digamma_first_hasDerivAt_second,
            `H50.symmetric_real_digamma_hasDerivAt_first,
            `H50.symmetric_real_digamma_hasSecondDeriv,
            `H50.symmetric_real_digamma_midpoint_eq_two_log_pi,
            `H50.symmetric_real_digamma_midpoint_minimum,
            `H50.symmetric_real_digamma_second_derivative_pos,
            `H50.tail_first_poly_pos,
            `H50.tiny_first_poly_pos,
            `H50.wGammaFactor_gamma_regular,
            `H50.wGammaFactor_norm_eq,
            `H50.w_horizontal_derivative_expression_nonpos_of_mu_zero,
            `H50Remainder.axialSum_continuousOn,
            `H50Remainder.axialSum_strictMono,
            `H50Remainder.axial_half_pos,
            `H50Remainder.axial_head4_lower,
            `H50Remainder.axial_large_pos,
            `H50Remainder.axial_quarter_neg,
            `H50Remainder.axial_root_exists,
            `H50Remainder.axial_tail4_lower,
            `H50Remainder.axial_term_strictMono,
            `H50Remainder.centered_cell_error_le,
            `H50Remainder.centered_cell_identity,
            `H50Remainder.centered_kernel_bound,
            `H50Remainder.cos_pi_hasDerivAt,
            `H50Remainder.cube_tail4_partial,
            `H50Remainder.curvatureDD_abs_le,
            `H50Remainder.curvatureDD_numerator_sq_le,
            `H50Remainder.curvatureDD_square_identity,
            `H50Remainder.curvatureD_abs_le,
            `H50Remainder.curvatureD_hasDerivAt,
            `H50Remainder.curvatureD_numerator_bound,
            `H50Remainder.curvatureD_tendsto_zero,
            `H50Remainder.curvaturePrimitive_hasDerivAt,
            `H50Remainder.curvaturePrimitive_tendsto_zero,
            `H50Remainder.curvatureSum_at_root_pos,
            `H50Remainder.curvatureSum_axis_lower,
            `H50Remainder.curvatureSum_axis_neg_below_root,
            `H50Remainder.curvatureSum_axis_strict,
            `H50Remainder.curvatureSum_duplication,
            `H50Remainder.curvatureSum_eq_digamma,
            `H50Remainder.curvatureSum_split3,
            `H50Remainder.curvature_double,
            `H50Remainder.curvature_finite_remainder,
            `H50Remainder.curvature_ge_neg_cube,
            `H50Remainder.curvature_hasDerivAt,
            `H50Remainder.curvature_hasSum_real,
            `H50Remainder.curvature_head_lower,
            `H50Remainder.curvature_leading_lower,
            `H50Remainder.curvature_shift_coarse,
            `H50Remainder.curvature_shift_lower,
            `H50Remainder.curvature_summable,
            `H50Remainder.curvature_tail_diff_lower,
            `H50Remainder.curvature_tail_diff_partial,
            `H50Remainder.curvature_tendsto_zero,
            `H50Remainder.curvature_tsum_positive,
            `H50Remainder.curvature_tsum_remainder,
            `H50Remainder.curvature_v_hasDerivAt,
            `H50Remainder.digamma_analytic_offreal,
            `H50Remainder.digamma_reflection_first,
            `H50Remainder.digamma_reflection_offreal,
            `H50Remainder.digamma_reflection_second,
            `H50Remainder.digamma_second_re_pos,
            `H50Remainder.digamma_sharp_threshold,
            `H50Remainder.finite_error_telescope,
            `H50Remainder.fourth_tail_partial,
            `H50Remainder.hasSum_digamma_second,
            `H50Remainder.horizontal_re_hasDerivAt,
            `H50Remainder.integerComplement_of_offreal,
            `H50Remainder.inv_square_summable,
            `H50Remainder.kernelDeriv_hasDerivAt,
            `H50Remainder.kernel_bounds,
            `H50Remainder.kernel_hasDerivAt,
            `H50Remainder.majorantPrimitive_bound,
            `H50Remainder.majorantPrimitive_hasDerivAt,
            `H50Remainder.majorantPrimitive_zero,
            `H50Remainder.nemes_margin,
            `H50Remainder.offreal_not_neg_nat,
            `H50Remainder.offreal_open,
            `H50Remainder.one_sub_complex_hasDerivAt,
            `H50Remainder.primitive_polynomial_bound,
            `H50Remainder.re_second_term,
            `H50Remainder.realDigammaLine_first,
            `H50Remainder.realDigammaLine_second,
            `H50Remainder.recip_four_le_telescoping,
            `H50Remainder.reflected_offreal,
            `H50Remainder.reflectionCotD_hasDerivAt,
            `H50Remainder.reflectionCot_hasDerivAt,
            `H50Remainder.reflection_trig_nonpos,
            `H50Remainder.reflection_trig_numerator,
            `H50Remainder.reflection_trig_zero,
            `H50Remainder.sharpMargin_pos,
            `H50Remainder.sharpPoly_certificate,
            `H50Remainder.sharpPoly_pos,
            `H50Remainder.sharp_threshold_exists,
            `H50Remainder.shifted_curvatureDD_abs_le,
            `H50Remainder.sin_pi_hasDerivAt,
            `H50Remainder.sin_pi_ne_zero_offreal,
            `H50Remainder.sinh_sq_ge_sq,
            `H50Remainder.symmetricDigamma_curvature_eq,
            `H50Remainder.symmetricDigamma_curvature_reduction,
            `H50Remainder.symmetricDigamma_first,
            `H50Remainder.symmetricDigamma_second,
            `H50Remainder.symmetric_curvature_symmetry,
            `H50Remainder.symmetric_curvature_zero_endpoint,
            `H50Remainder.symmetric_reflection_nonpos,
            `H50Remainder.symmetric_strictConvex_iff,
            `H50Remainder.trapezoid_cell_identity,
            `H50Remainder.trigamma_term_hasDerivAt,
            `H50Remainder.unitRatio_hasDerivAt] do
    match env.find? n with
    | some (.thmInfo _) => pure ()
    | _ => throwError "expected theorem constant: {n}"

#print axioms H50.curvature_cubic_majorant_summable
#print axioms H50.curvature_cubic_partial_le_nine
#print axioms H50.curvature_cubic_shifted_partial_le_three
#print axioms H50.curvature_cubic_tail8_partial_le_three_over_49
#print axioms H50.curvature_full_q_split8
#print axioms H50.curvature_head8_gt_six_over_49
#print axioms H50.curvature_q_series_uniform_nonneg
#print axioms H50.curvature_q_tail8_finite_lower
#print axioms H50.curvature_q_tail8_summable
#print axioms H50.curvature_q_tail8_tsum_lower
#print axioms H50.curvature_q_two_tail8_lower
#print axioms H50.curvature_source_neg_r_hasDerivAt_q
#print axioms H50.curvature_source_neg_r_tsum_hasDerivAt_q
#print axioms H50.curvature_source_q_abs_le_majorant
#print axioms H50.curvature_source_q_abs_summable
#print axioms H50.curvature_source_q_tail8_abs_majorant
#print axioms H50.curvature_source_r_abs_le_majorant
#print axioms H50.curvature_square_majorant_summable
#print axioms H50.digamma_left_sign64_of_constants
#print axioms H50.digamma_left_sign64_of_gamma_only
#print axioms H50.digamma_left_sign64_unconditional
#print axioms H50.digamma_left_sign_of_finite_bounds
#print axioms H50.digamma_right_sign64_of_constants
#print axioms H50.digamma_right_sign64_of_gamma_only
#print axioms H50.digamma_right_sign64_unconditional
#print axioms H50.digamma_right_sign_of_finite_bounds
#print axioms H50.digamma_source_finite_tail_bound
#print axioms H50.digamma_source_infinite_tail_bound
#print axioms H50.digamma_source_prefix_tail_split
#print axioms H50.digamma_source_tail_summable
#print axioms H50.digamma_source_term_hasDerivAt
#print axioms H50.digamma_source_term_le_majorant
#print axioms H50.digamma_source_term_nonneg
#print axioms H50.digamma_source_tsum_hasDerivAt_first
#print axioms H50.digamma_term_decompose
#print axioms H50.digamma_term_ge_telescoping_base
#print axioms H50.digamma_term_le_majorant
#print axioms H50.digamma_term_le_telescoping
#print axioms H50.digamma_term_nonneg
#print axioms H50.finite_source_eighth_eight_left
#print axioms H50.finite_source_eighth_eight_right
#print axioms H50.finite_source_fifth_eight_left
#print axioms H50.finite_source_fifth_eight_right
#print axioms H50.finite_source_fourth_eight_left
#print axioms H50.finite_source_fourth_eight_right
#print axioms H50.finite_source_prefix_eight_left
#print axioms H50.finite_source_prefix_eight_right
#print axioms H50.finite_source_prefix_sixteen_left
#print axioms H50.finite_source_prefix_sixteen_right
#print axioms H50.finite_source_prefix_sixtyfour_left
#print axioms H50.finite_source_prefix_sixtyfour_right
#print axioms H50.finite_source_prefix_thirtytwo_left
#print axioms H50.finite_source_prefix_thirtytwo_right
#print axioms H50.finite_source_second_eight_left
#print axioms H50.finite_source_second_eight_right
#print axioms H50.finite_source_seventh_eight_left
#print axioms H50.finite_source_seventh_eight_right
#print axioms H50.finite_source_sixth_eight_left
#print axioms H50.finite_source_sixth_eight_right
#print axioms H50.finite_source_third_eight_left
#print axioms H50.finite_source_third_eight_right
#print axioms H50.gamma_lower_from_h1024
#print axioms H50.gamma_original_interval
#print axioms H50.gamma_upper_from_h1024
#print axioms H50.harmonic1024_rational_interval
#print axioms H50.hasDerivAt_log_norm_complex_of_nonzero
#print axioms H50.log1024_eq_ten_logtwo
#print axioms H50.log_pi_lower_short
#print axioms H50.log_pi_upper_short
#print axioms H50.lowerBound_upper_endpoint_gt_lipschitz_loss
#print axioms H50.lowerBound_upper_endpoint_pos
#print axioms H50.middle_first_poly_neg
#print axioms H50.mu_twice_ordinate_identity
#print axioms H50.nonnegative_mu_zero_in_corridor
#print axioms H50.nonnegative_mu_zero_in_corridor_of_digamma_signs
#print axioms H50.nonnegative_mu_zero_in_corridor_unconditional
#print axioms H50.q_bin_negative_lower
#print axioms H50.q_bin_positive_lower
#print axioms H50.q_small_lower_one_over_21
#print axioms H50.rational_f_hasDerivAt_r
#print axioms H50.rational_f_second_derivative_eq_neg_q
#print axioms H50.rational_q_abs_le_six_recip_cube
#print axioms H50.rational_r_abs_le_recip_sq
#print axioms H50.rational_r_hasDerivAt_neg_q
#print axioms H50.real_digamma_vertical_hasDerivAt_first
#print axioms H50.real_digamma_vertical_hasSecondDeriv
#print axioms H50.recip_cube_le_telescoping
#print axioms H50.recip_sq_le_telescoping
#print axioms H50.small_second_poly_pos
#print axioms H50.sourceDigammaFirst_hasDerivAt_second
#print axioms H50.sourceDigammaFormula_eq_real_digamma
#print axioms H50.sourceDigammaFormula_hasDerivAt_first
#print axioms H50.sourceDigammaFormula_hasSecondDeriv
#print axioms H50.source_finite_block_split
#print axioms H50.source_prefix64_tail_split
#print axioms H50.source_prefix_split_eight_eight
#print axioms H50.source_prefix_split_sixteen_eight_eight
#print axioms H50.source_prefix_split_thirtytwo_four_eights
#print axioms H50.source_tail64_base_lower
#print axioms H50.source_tail64_finite_upper
#print axioms H50.source_tail64_first8_right
#print axioms H50.source_tail64_infinite_right_lower
#print axioms H50.source_tail64_infinite_upper
#print axioms H50.source_tail64_summable
#print axioms H50.symmetric_digamma_H50_of_nonnegative_mu_zero
#print axioms H50.symmetric_digamma_height_transfer_of_nonnegative_mu_zero
#print axioms H50.symmetric_real_digamma_deriv_midpoint_zero
#print axioms H50.symmetric_real_digamma_first_hasDerivAt_second
#print axioms H50.symmetric_real_digamma_hasDerivAt_first
#print axioms H50.symmetric_real_digamma_hasSecondDeriv
#print axioms H50.symmetric_real_digamma_midpoint_eq_two_log_pi
#print axioms H50.symmetric_real_digamma_midpoint_minimum
#print axioms H50.symmetric_real_digamma_second_derivative_pos
#print axioms H50.tail_first_poly_pos
#print axioms H50.tiny_first_poly_pos
#print axioms H50.wGammaFactor_gamma_regular
#print axioms H50.wGammaFactor_norm_eq
#print axioms H50.w_horizontal_derivative_expression_nonpos_of_mu_zero
#print axioms H50Remainder.axialSum_continuousOn
#print axioms H50Remainder.axialSum_strictMono
#print axioms H50Remainder.axial_half_pos
#print axioms H50Remainder.axial_head4_lower
#print axioms H50Remainder.axial_large_pos
#print axioms H50Remainder.axial_quarter_neg
#print axioms H50Remainder.axial_root_exists
#print axioms H50Remainder.axial_tail4_lower
#print axioms H50Remainder.axial_term_strictMono
#print axioms H50Remainder.centered_cell_error_le
#print axioms H50Remainder.centered_cell_identity
#print axioms H50Remainder.centered_kernel_bound
#print axioms H50Remainder.cos_pi_hasDerivAt
#print axioms H50Remainder.cube_tail4_partial
#print axioms H50Remainder.curvatureDD_abs_le
#print axioms H50Remainder.curvatureDD_numerator_sq_le
#print axioms H50Remainder.curvatureDD_square_identity
#print axioms H50Remainder.curvatureD_abs_le
#print axioms H50Remainder.curvatureD_hasDerivAt
#print axioms H50Remainder.curvatureD_numerator_bound
#print axioms H50Remainder.curvatureD_tendsto_zero
#print axioms H50Remainder.curvaturePrimitive_hasDerivAt
#print axioms H50Remainder.curvaturePrimitive_tendsto_zero
#print axioms H50Remainder.curvatureSum_at_root_pos
#print axioms H50Remainder.curvatureSum_axis_lower
#print axioms H50Remainder.curvatureSum_axis_neg_below_root
#print axioms H50Remainder.curvatureSum_axis_strict
#print axioms H50Remainder.curvatureSum_duplication
#print axioms H50Remainder.curvatureSum_eq_digamma
#print axioms H50Remainder.curvatureSum_split3
#print axioms H50Remainder.curvature_double
#print axioms H50Remainder.curvature_finite_remainder
#print axioms H50Remainder.curvature_ge_neg_cube
#print axioms H50Remainder.curvature_hasDerivAt
#print axioms H50Remainder.curvature_hasSum_real
#print axioms H50Remainder.curvature_head_lower
#print axioms H50Remainder.curvature_leading_lower
#print axioms H50Remainder.curvature_shift_coarse
#print axioms H50Remainder.curvature_shift_lower
#print axioms H50Remainder.curvature_summable
#print axioms H50Remainder.curvature_tail_diff_lower
#print axioms H50Remainder.curvature_tail_diff_partial
#print axioms H50Remainder.curvature_tendsto_zero
#print axioms H50Remainder.curvature_tsum_positive
#print axioms H50Remainder.curvature_tsum_remainder
#print axioms H50Remainder.curvature_v_hasDerivAt
#print axioms H50Remainder.digamma_analytic_offreal
#print axioms H50Remainder.digamma_reflection_first
#print axioms H50Remainder.digamma_reflection_offreal
#print axioms H50Remainder.digamma_reflection_second
#print axioms H50Remainder.digamma_second_re_pos
#print axioms H50Remainder.digamma_sharp_threshold
#print axioms H50Remainder.finite_error_telescope
#print axioms H50Remainder.fourth_tail_partial
#print axioms H50Remainder.hasSum_digamma_second
#print axioms H50Remainder.horizontal_re_hasDerivAt
#print axioms H50Remainder.integerComplement_of_offreal
#print axioms H50Remainder.inv_square_summable
#print axioms H50Remainder.kernelDeriv_hasDerivAt
#print axioms H50Remainder.kernel_bounds
#print axioms H50Remainder.kernel_hasDerivAt
#print axioms H50Remainder.majorantPrimitive_bound
#print axioms H50Remainder.majorantPrimitive_hasDerivAt
#print axioms H50Remainder.majorantPrimitive_zero
#print axioms H50Remainder.nemes_margin
#print axioms H50Remainder.offreal_not_neg_nat
#print axioms H50Remainder.offreal_open
#print axioms H50Remainder.one_sub_complex_hasDerivAt
#print axioms H50Remainder.primitive_polynomial_bound
#print axioms H50Remainder.re_second_term
#print axioms H50Remainder.realDigammaLine_first
#print axioms H50Remainder.realDigammaLine_second
#print axioms H50Remainder.recip_four_le_telescoping
#print axioms H50Remainder.reflected_offreal
#print axioms H50Remainder.reflectionCotD_hasDerivAt
#print axioms H50Remainder.reflectionCot_hasDerivAt
#print axioms H50Remainder.reflection_trig_nonpos
#print axioms H50Remainder.reflection_trig_numerator
#print axioms H50Remainder.reflection_trig_zero
#print axioms H50Remainder.sharpMargin_pos
#print axioms H50Remainder.sharpPoly_certificate
#print axioms H50Remainder.sharpPoly_pos
#print axioms H50Remainder.sharp_threshold_exists
#print axioms H50Remainder.shifted_curvatureDD_abs_le
#print axioms H50Remainder.sin_pi_hasDerivAt
#print axioms H50Remainder.sin_pi_ne_zero_offreal
#print axioms H50Remainder.sinh_sq_ge_sq
#print axioms H50Remainder.symmetricDigamma_curvature_eq
#print axioms H50Remainder.symmetricDigamma_curvature_reduction
#print axioms H50Remainder.symmetricDigamma_first
#print axioms H50Remainder.symmetricDigamma_second
#print axioms H50Remainder.symmetric_curvature_symmetry
#print axioms H50Remainder.symmetric_curvature_zero_endpoint
#print axioms H50Remainder.symmetric_reflection_nonpos
#print axioms H50Remainder.symmetric_strictConvex_iff
#print axioms H50Remainder.trapezoid_cell_identity
#print axioms H50Remainder.trigamma_term_hasDerivAt
#print axioms H50Remainder.unitRatio_hasDerivAt
