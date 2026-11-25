#include "mini/branch_lowering.hpp"

namespace mini {

bool BranchLowering::lowerConditional(const BasicBlock& block, std::string& outCpp) {
    const auto& succ = block.successors();
    if (succ.size() != 2) {
        return false;
    }
    outCpp = "if (cond) { " + emitJump(succ[0]) + " } else { " + emitJump(succ[1]) + " }";
    return true;
}

bool BranchLowering::lowerUnconditional(const BasicBlock& block, std::string& outCpp) {
    const auto& succ = block.successors();
    if (succ.size() != 1) {
        return false;
    }
    outCpp = emitJump(succ[0]);
    return true;
}

std::string BranchLowering::emitJump(BlockId target) const {
    return "goto bb" + std::to_string(target) + ";";
}

}  // namespace mini
