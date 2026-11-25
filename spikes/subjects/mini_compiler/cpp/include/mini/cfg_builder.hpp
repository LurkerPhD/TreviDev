#pragma once
#include <cstddef>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include "mini/cfg.hpp"
#include "mini/types.hpp"

namespace mini {

class ControlFlowBuilder {
public:
    void declareLabel(const std::string& name);
    void addBranch(BlockId from, const LabelRef& target, BranchKind kind);
    void buildBlocks(ControlFlowGraph& graph);
    bool resolveTargets(const ControlFlowGraph& graph);
    void buildEdges(ControlFlowGraph& graph);
    BlockId resolve(int rawId) const;
    BlockId resolve(const LabelRef& label) const;

private:
    struct PendingBranch {
        BlockId from;
        LabelRef target;
        BranchKind kind;
    };

    bool validateEdge(BlockId from, BlockId to) const;

    std::vector<std::string> declared_;
    std::map<std::string, BlockId> labels_;
    std::vector<PendingBranch> pending_;
    std::vector<std::pair<BlockId, BlockId>> resolved_;
    std::size_t blockLimit_ = 0;
};

}  // namespace mini
