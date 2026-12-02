use dspf_parse::dspf::{netlist::AggrNet, Dspf};
use serde_json::json;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 4 || args[2] == args[3] {
        return Err("expected FILE VICTIM DISTINCT_PARTNER".into());
    }
    let parsed = Dspf::load(&args[1], None)?;
    let nl = &parsed.netlist;
    let report = nl.get_layer_capacitors(&args[2], AggrNet::Net(args[3].clone()))?;
    let rows: Vec<_> = report.table.iter().map(|r| json!({
        "victim_layer": r.layer_names.0, "partner_layer": r.layer_names.1, "fF": r.cap * 1e15
    })).collect();
    println!("{}", json!({"backend": "chwa/dspf-parse", "capacitors": nl.capacitors.len(),
        "resistors": nl.all_nets.iter().map(|n| n.resistors.len()).sum::<usize>(),
        "coupling_fF": report.total_cap * 1e15, "layers": rows}));
    Ok(())
}
