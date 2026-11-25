#pragma once
#include <string>
#include <vector>

#include "mini/types.hpp"

namespace mini {

class BasicBlock {
public:
    explicit BasicBlock(BlockId id, std::string label = "");

    BlockId id() const;
    const std::string& label() const;
    void addInstruction(const std::string& op);
    void addSuccessor(BlockId target);
    const std::vector<BlockId>& successors() const;
    const std::vector<std::string>& instructions() const;

private:
    void normalizeSuccessors();

    BlockId id_;
    std::string label_;
    std::vector<std::string> instrs_;
    std::vector<BlockId> succ_;
};

}  // namespace mini
