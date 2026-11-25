#include "mini/cfg_builder.hpp"

namespace mini {

void ControlFlowBuilder::declareLabel(const std::string& name) { declared_.push_back(name); }

void ControlFlowBuilder::addBranch(BlockId from, const LabelRef& target, BranchKind kind) {
    pending_.push_back(PendingBranch{from, target, kind});
}

void ControlFlowBuilder::buildBlocks(ControlFlowGraph& graph) {
    for (const auto& name : declared_) {
        if (labels_.count(name) == 0) {
            labels_[name] = graph.createBlock(name);
        }
    }
    blockLimit_ = graph.blockCount();
}

bool ControlFlowBuilder::resolveTargets(const ControlFlowGraph& graph) {
    resolved_.clear();
    bool ok = true;
    for (const auto& branch : pending_) {
        BlockId to = resolve(branch.target);
        if (to == kInvalidBlock || to >= graph.blockCount()) {
            ok = false;
            continue;
        }
        resolved_.emplace_back(branch.from, to);
    }
    return ok;
}

void ControlFlowBuilder::buildEdges(ControlFlowGraph& graph) {
    for (const auto& edge : resolved_) {
        if (validateEdge(edge.first, edge.second)) {
            graph.addEdge(edge.first, edge.second);
        }
    }
}

BlockId ControlFlowBuilder::resolve(int rawId) const {
    if (rawId < 0 || static_cast<std::size_t>(rawId) >= blockLimit_) {
        return kInvalidBlock;
    }
    return static_cast<BlockId>(rawId);
}

BlockId ControlFlowBuilder::resolve(const LabelRef& label) const {
    auto it = labels_.find(label.name);
    return it == labels_.end() ? kInvalidBlock : it->second;
}

bool ControlFlowBuilder::validateEdge(BlockId from, BlockId to) const {
    return from < blockLimit_ && to < blockLimit_;
}

}  // namespace mini
