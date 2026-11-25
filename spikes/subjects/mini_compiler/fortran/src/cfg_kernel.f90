module cfg_kernel
  use branch_types
  implicit none

contains

  function classify_edge(to_id) result(d)
    integer, intent(in) :: to_id
    type(branch_desc) :: d
    d = describe_branch(to_id)
  end function classify_edge

  integer function count_edges(adjacency, n_blocks)
    integer, intent(in) :: n_blocks
    integer, intent(in) :: adjacency(n_blocks, n_blocks)
    count_edges = count(adjacency /= 0)
  end function count_edges

  logical function validate_cfg(adjacency, n_blocks)
    integer, intent(in) :: n_blocks
    integer, intent(in) :: adjacency(n_blocks, n_blocks)
    integer :: i
    validate_cfg = .true.
    do i = 1, n_blocks - 1
       if (count(adjacency(i, :) /= 0) == 0) then
          validate_cfg = .false.
          return
       end if
    end do
  end function validate_cfg

end module cfg_kernel
