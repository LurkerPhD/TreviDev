#pragma once
#include <cstdint>
#include <string>

namespace mini {

enum class BranchKind { Conditional, Unconditional, Return };

using BlockId = std::uint32_t;

constexpr BlockId kInvalidBlock = 0xFFFFFFFFu;

struct LabelRef {
    std::string name;
};

}  // namespace mini
