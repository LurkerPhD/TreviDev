#pragma once
#include <string>

#include "mini/basic_block.hpp"
#include "mini/types.hpp"

namespace mini {

class BranchLowering {
public:
    bool lowerConditional(const BasicBlock& block, std::string& outCpp);
    bool lowerUnconditional(const BasicBlock& block, std::string& outCpp);

private:
    std::string emitJump(BlockId target) const;
};

}  // namespace mini
