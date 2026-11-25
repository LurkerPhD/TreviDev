#include "mini/basic_block.hpp"

#include <algorithm>
#include <utility>

namespace mini {

BasicBlock::BasicBlock(BlockId id, std::string label) : id_(id), label_(std::move(label)) {}

BlockId BasicBlock::id() const { return id_; }

const std::string& BasicBlock::label() const { return label_; }

void BasicBlock::addInstruction(const std::string& op) { instrs_.push_back(op); }

void BasicBlock::addSuccessor(BlockId target) {
    succ_.push_back(target);
    normalizeSuccessors();
}

const std::vector<BlockId>& BasicBlock::successors() const { return succ_; }

const std::vector<std::string>& BasicBlock::instructions() const { return instrs_; }

void BasicBlock::normalizeSuccessors() {
    std::sort(succ_.begin(), succ_.end());
    succ_.erase(std::unique(succ_.begin(), succ_.end()), succ_.end());
}

}  // namespace mini
