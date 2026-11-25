#pragma once
#include <cstddef>
#include <string>
#include <vector>

#include "mini/basic_block.hpp"
#include "mini/types.hpp"

namespace mini {

class ControlFlowGraph {
public:
    BlockId createBlock(const std::string& label = "");
    BasicBlock* findBlock(BlockId id);
    BasicBlock* findBlock(const std::string& label);
    void addEdge(BlockId from, BlockId to);
    std::size_t blockCount() const;

    template <typename Fn>
    void forEachBlock(Fn&& fn) const {
        for (const auto& block : blocks_) {
            fn(block);
        }
    }

private:
    std::vector<BasicBlock> blocks_;
};

}  // namespace mini
