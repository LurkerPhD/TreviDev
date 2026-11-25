#include "mini/cfg.hpp"

namespace mini {

BlockId ControlFlowGraph::createBlock(const std::string& label) {
    BlockId id = static_cast<BlockId>(blocks_.size());
    blocks_.emplace_back(id, label);
    return id;
}

BasicBlock* ControlFlowGraph::findBlock(BlockId id) {
    return id < blocks_.size() ? &blocks_[id] : nullptr;
}

BasicBlock* ControlFlowGraph::findBlock(const std::string& label) {
    for (auto& block : blocks_) {
        if (block.label() == label) {
            return &block;
        }
    }
    return nullptr;
}

void ControlFlowGraph::addEdge(BlockId from, BlockId to) {
    BasicBlock* block = findBlock(from);
    if (block != nullptr && to < blocks_.size()) {
        block->addSuccessor(to);
    }
}

std::size_t ControlFlowGraph::blockCount() const { return blocks_.size(); }

}  // namespace mini
