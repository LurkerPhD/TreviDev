module branch_types
  implicit none
  integer, parameter :: BRANCH_CONDITIONAL = 1
  integer, parameter :: BRANCH_UNCONDITIONAL = 2
  integer, parameter :: BRANCH_RETURN = 3

  type :: branch_desc
     integer :: kind_code = 0
     integer :: target_id = -1
  end type branch_desc

  interface describe_branch
     module procedure describe_by_id, describe_by_kind
  end interface describe_branch

contains

  function describe_by_id(target_id) result(d)
    integer, intent(in) :: target_id
    type(branch_desc) :: d
    d%kind_code = BRANCH_UNCONDITIONAL
    d%target_id = target_id
  end function describe_by_id

  function describe_by_kind(kind_name) result(d)
    character(len=*), intent(in) :: kind_name
    type(branch_desc) :: d
    select case (trim(kind_name))
    case ('conditional')
       d%kind_code = BRANCH_CONDITIONAL
    case ('return')
       d%kind_code = BRANCH_RETURN
    case default
       d%kind_code = BRANCH_UNCONDITIONAL
    end select
  end function describe_by_kind

end module branch_types
