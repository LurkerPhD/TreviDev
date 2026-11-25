program test_driver
  use branch_types
  use cfg_kernel
  implicit none
  integer :: adj(3, 3)
  type(branch_desc) :: d1, d2, d3

  adj = 0
  adj(1, 2) = 1
  adj(2, 2) = 1
  adj(2, 3) = 1

  d1 = describe_branch(2)
  d2 = describe_branch('conditional')
  d3 = classify_edge(3)

  if (count_edges(adj, 3) /= 3) error stop 'count_edges mismatch'
  if (.not. validate_cfg(adj, 3)) error stop 'validate_cfg mismatch'
  if (d1%kind_code /= BRANCH_UNCONDITIONAL .or. d1%target_id /= 2) error stop 'describe_by_id mismatch'
  if (d2%kind_code /= BRANCH_CONDITIONAL) error stop 'describe_by_kind mismatch'
  if (d3%target_id /= 3) error stop 'classify_edge mismatch'
  print *, 'mini_compiler fortran smoke OK'
end program test_driver
