#include <iostream>
#include <iomanip>
#include <limits>
#include "parser-spef.hpp"

// One row per D_NET, in the units printed in the header. The Python adapter
// interprets these as records, not unique physical coupling capacitors.
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    spef::Spef circuit;
    if (!circuit.read(argv[1]) || circuit.nets.empty()) {
        std::cerr << "SPEF read failed";
        if (circuit.error) std::cerr << " at line " << circuit.error->line_number;
        std::cerr << '\n';
        return 2;
    }
    circuit.expand_name();
    std::cout << circuit.capacitance_unit << '\t' << circuit.resistance_unit << '\n';
    std::cout << std::setprecision(std::numeric_limits<float>::max_digits10);
    for (const auto &net : circuit.nets) {
        std::cout << net.name << '\t' << net.lcap << '\t' << net.caps.size()
                  << '\t' << net.ress.size() << '\n';
    }
}
