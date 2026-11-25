#include <cstdlib>
#include <iostream>
#include <string>

#include "mini/branch_lowering.hpp"
#include "mini/cfg.hpp"
#include "mini/cfg_builder.hpp"

int main() {
    using namespace mini;

    ControlFlowGraph graph;
    ControlFlowBuilder builder;
    builder.declareLabel("entry");
    builder.declareLabel("body");
    builder.declareLabel("exit");
    builder.buildBlocks(graph);

    builder.addBranch(0, LabelRef{"body"}, BranchKind::Unconditional);
    builder.addBranch(1, LabelRef{"body"}, BranchKind::Conditional);  // loop back-edge
    builder.addBranch(1, LabelRef{"exit"}, BranchKind::Conditional);

    if (!builder.resolveTargets(graph)) {
        std::cerr << "resolveTargets failed\n";
        return EXIT_FAILURE;
    }
    builder.buildEdges(graph);

    BranchLowering lowering;
    std::string out;
    if (!lowering.lowerUnconditional(*graph.findBlock("entry"), out) || out != "goto bb1;") {
        std::cerr << "unconditional lowering mismatch: " << out << "\n";
        return EXIT_FAILURE;
    }
    if (!lowering.lowerConditional(*graph.findBlock(1), out) ||
        out != "if (cond) { goto bb1; } else { goto bb2; }") {
        std::cerr << "conditional lowering mismatch: " << out << "\n";
        return EXIT_FAILURE;
    }

    std::size_t seen = 0;
    graph.forEachBlock([&seen](const BasicBlock&) { ++seen; });
    if (seen != 3 || builder.resolve(7) != kInvalidBlock) {
        std::cerr << "graph shape mismatch\n";
        return EXIT_FAILURE;
    }
    std::cout << "mini_compiler smoke OK\n";
    return EXIT_SUCCESS;
}
