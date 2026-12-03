//! irpf-peek — read one IRPF v2 bundle through ROCprofGUI's headless profile-core
//! and print the dispatch tables the apu-prof-20261203 capture record asks for.
//!
//!   cargo run --release -- <bundle.irpf> [kernels.csv]
//!
//! Everything printed here comes from `profile_core::irpf::summarize` and
//! `profile_core::project::load_input` (the same router the GUI/MCP use). Nothing
//! is estimated: durations are the producer's own dispatch start/end ticks.

use profile_core::irpf;
use profile_core::model::{Capture, Dispatch};
use profile_core::project::load_input;
use profile_core::interval_union;

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::sync::Arc;

/// Kernel -> family. Hand-assigned from the 52 names the bundle carries, in the
/// families the task names (prefill GEMM / MoE / attention / norm+conv / quantize
/// / combine / other). Emitted in the CSV so the mapping is auditable.
fn family(kernel: &str) -> &'static str {
    match kernel {
        // combine (the two explicit reduce/combine kernels of the attn and MoE paths)
        "g16_ink_attn_combine_listed" | "g_moe_combine_sorted_lv" => "combine",
        // MoE (routing, scales, bucketing and the two expert-GEMM quant variants)
        "g_moe_bucket" | "g_moe_gdn_nvfp4_k1152" | "g_moe_gdn_q8_0_k1152"
        | "g_moe_ggu_nvfp4_fused_sc_k2304" | "g_moe_ggu_q8_0_fused_k2304"
        | "g_moe_route_tr_live" | "g_moe_wscale_lv" => "moe",
        // attention (flash2 partial/full, swa variants, listed splits, fallback)
        "g16_ink_attn_split_listed" | "g16_ink_attn_split_listed_swa"
        | "g_attention_fallback_list" | "g_ink_attention_flash2_partial"
        | "g_ink_attention_flash2_partial_swa" | "g_ink_attention_flash2_swa"
        | "g_ink_attention_flash2_ts2" => "attention",
        // dense projection GEMMs (the prefill GEMM family)
        "g_gemm_f32_store" | "g_gemm_q8_0_store_m256" | "g_ink_bf16_proj" | "g_ink_mix2"
        | "g_ink_mix3" | "g_ink_mix4" | "g_ink_mix5" => "prefill_gemm",
        // norm + short-conv plumbing
        "g_ink_concat_rms_lv" | "g_ink_rms_norm_plane_lv" | "g_ink_rms_norm_plane_f16_lv"
        | "g_ink_sconv_commit_c1024" | "g_ink_sconv_commit_c2304"
        | "g_ink_sconv_commit_kv_c1024" | "g_ink_sconv_stat_c1024"
        | "g_ink_sconv_stat_c2304" | "g_ink_sconvt_dyn_kv_prep_store"
        | "g_ink_sconvt_stat_add_c2304_lv" => "norm_conv",
        // activation/weight quantization and row scaling
        "g_head_mv_t4_q8_p40" | "g_prep_q8_0_q4_0" | "g_quant_q8"
        | "g_row_scale_f16_live_lv" | "g_row_scale_f16_tiles" => "quantize",
        // everything else: embedding, token metadata, control, copies, swa bookkeeping
        _ => "other",
    }
}

/// Global work-item count of a `"<x> × <y> × <z>"` grid string (the bundle's
/// metadata defines grid as workgroup count x workgroup size = global work
/// items, i.e. rocprofv3 Grid_Size), if recorded.
fn work_items(grid: &str) -> Option<u64> {
    let mut n = 1u64;
    for d in grid.split('×') {
        n = n.checked_mul(d.trim().parse::<u64>().ok()?)?;
    }
    Some(n)
}

/// Linear-interpolated percentile of a sorted slice.
fn pct(sorted: &[f64], p: f64) -> f64 {
    match sorted.len() {
        0 => f64::NAN,
        1 => sorted[0],
        n => {
            let idx = (n - 1) as f64 * p;
            let lo = idx.floor() as usize;
            let hi = (lo + 1).min(n - 1);
            sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo as f64)
        }
    }
}

struct Row {
    kernel: String,
    fam: &'static str,
    n: usize,
    total: f64,
    mean: f64,
    p50: f64,
    min: f64,
    max: f64,
    first: f64,
    last: f64,
    grids: Vec<String>,
}

fn main() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let bundle = args.get(0).cloned().unwrap_or_else(|| {
        eprintln!("usage: irpf-peek <bundle.irpf> [kernels.csv]");
        std::process::exit(2);
    });
    let csv = args.get(1).cloned();
    let path = Path::new(&bundle);

    println!("bundle: {bundle}  bytes: {}", std::fs::metadata(path).map_err(|e| e.to_string())?.len());

    // --- structural summary straight from the bundle's records -------------------
    let summary = irpf::summarize(path)?;
    println!("\n== irpf::summarize ==");
    println!("{}", serde_json::to_string_pretty(&summary).map_err(|e| e.to_string())?);

    // --- the capture the same crate builds from those records --------------------
    let cancelled = Arc::new(AtomicBool::new(false));
    let cap: Capture = load_input(path, cancelled)?;
    println!("\n== capture ==");
    println!(
        "format={} unit={} origin={} start={:.1} end={:.1} span={:.1} ns",
        cap.format, cap.unit, cap.origin, cap.start, cap.end, cap.end - cap.start
    );
    println!("dispatches={} codeObjects={} waves={} intervals={} counters={} eventCounters={} hostCalls={} markers={} decoderEvents={}",
        cap.dispatches.len(), cap.code_objects.len(), cap.waves.len(), cap.intervals.len(),
        cap.counters.len(), cap.event_counters.len(), cap.host_calls.len(), cap.markers.len(),
        cap.decoder_events.len());
    for w in &cap.warnings {
        println!("warning: {w}");
    }

    // --- per-kernel dispatch table ----------------------------------------------
    let mut grouped: BTreeMap<&str, Vec<&Dispatch>> = BTreeMap::new();
    for d in &cap.dispatches {
        grouped.entry(&d.kernel).or_default().push(d);
    }
    let mut rows: Vec<Row> = grouped
        .iter()
        .map(|(k, ds)| {
            let mut durs: Vec<f64> = ds.iter().map(|d| d.end - d.start).collect();
            durs.sort_by(|a, b| a.total_cmp(b));
            let total: f64 = durs.iter().sum();
            let mut grids: Vec<String> = ds.iter().map(|d| d.grid.clone()).collect();
            grids.sort();
            grids.dedup();
            Row {
                kernel: k.to_string(),
                fam: family(k),
                n: ds.len(),
                total,
                mean: total / ds.len() as f64,
                p50: pct(&durs, 0.50),
                min: durs[0],
                max: *durs.last().unwrap(),
                first: ds.iter().map(|d| d.start).fold(f64::INFINITY, f64::min),
                last: ds.iter().map(|d| d.end).fold(f64::NEG_INFINITY, f64::max),
                grids,
            }
        })
        .collect();
    rows.sort_by(|a, b| b.total.total_cmp(&a.total));
    let grand: f64 = rows.iter().map(|r| r.total).sum();
    println!("\n== per-kernel ({} distinct kernels, {} records, {:.6} ms total) ==",
        rows.len(), cap.dispatches.len(), grand / 1e6);
    println!("{:<34} {:<13} {:>5} {:>11} {:>9} {:>9} {:>9} {:>10} {:>7}",
        "kernel", "family", "n", "total_ms", "mean_ms", "p50_ms", "min_ms", "max_ms", "share");
    for (i, r) in rows.iter().enumerate() {
        let tag = if i < 30 { "" } else { "(>30)" };
        println!("{:<34} {:<13} {:>5} {:>11.3} {:>9.3} {:>9.3} {:>9.3} {:>10.3} {:>6.2}% {tag}",
            r.kernel, r.fam, r.n, r.total / 1e6, r.mean / 1e6, r.p50 / 1e6,
            r.min / 1e6, r.max / 1e6, 100.0 * r.total / grand);
    }

    // --- family rollup -----------------------------------------------------------
    let mut fam: BTreeMap<&str, (usize, f64)> = BTreeMap::new();
    for r in &rows {
        let e = fam.entry(r.fam).or_insert((0, 0.0));
        e.0 += r.n;
        e.1 += r.total;
    }
    println!("\n== family rollup ==");
    for (f, (n, t)) in &fam {
        println!("{:<13} {:>5} records  {:>11.3} ms  {:>6.2}%", f, n, t / 1e6, 100.0 * t / grand);
    }

    // --- decode-shaped work ------------------------------------------------------
    // Two views, both measured (no modelling of "what a decode step costs"):
    //  (a) the LM-head/token-evaluation kernels — this is what a row's decode
    //      step ends in, so one occurrence == one sampled token;
    //  (b) every dispatch whose *global* work-item count is <= 65 536, i.e. one
    //      1024x256 tile or less. The 4 096-token prefill-chunk signature in this
    //      bundle is 1 048 576 (= 4096 x 256), so <= 65 536 is at most a 1/16 tile.
    const HEAD: [&str; 3] = ["g_quant_q8", "g_head_mv_t4_q8_p40", "g_head_select"];
    let head: Vec<&Dispatch> = cap
        .dispatches
        .iter()
        .filter(|d| HEAD.contains(&d.kernel.as_str()))
        .collect();
    let head_total: f64 = head.iter().map(|d| d.end - d.start).sum();
    println!(
        "\n== decode-shaped (a) LM-head path {} records {:.6} ms ({:.4}% of captured dispatch time) ==",
        head.len(),
        head_total / 1e6,
        100.0 * head_total / grand
    );
    for d in &head {
        println!(
            "  {:<22} start {:>16.1} ns  dur {:>9.6} ms  grid {}",
            d.kernel, d.start, (d.end - d.start) / 1e6, d.grid
        );
    }
    let tiny: Vec<&Dispatch> = cap
        .dispatches
        .iter()
        .filter(|d| work_items(&d.grid).is_some_and(|g| g <= 65_536))
        .collect();
    let tiny_total: f64 = tiny.iter().map(|d| d.end - d.start).sum();
    println!(
        "== decode-shaped (b) grids <= 65536 global work items: {} records, {:.6} ms, {:.4}% of captured dispatch time ==",
        tiny.len(), tiny_total / 1e6, 100.0 * tiny_total / grand
    );
    let mut tiny_by: BTreeMap<&str, (usize, f64)> = BTreeMap::new();
    for d in &tiny {
        let e = tiny_by.entry(&d.kernel).or_insert((0, 0.0));
        e.0 += 1;
        e.1 += d.end - d.start;
    }
    let mut tiny_rows: Vec<(&str, usize, f64)> =
        tiny_by.iter().map(|(k, v)| (*k, v.0, v.1)).collect();
    tiny_rows.sort_by(|a, b| b.2.total_cmp(&a.2));
    for (k, n, t) in tiny_rows {
        println!("  {k:<34} {:>4} records  {:.6} ms", n, t / 1e6);
    }

    // --- per-queue ---------------------------------------------------------------
    println!("\n== per-queue ==");
    let mut qs: BTreeMap<&str, Vec<&Dispatch>> = BTreeMap::new();
    for d in &cap.dispatches {
        qs.entry(&d.queue).or_default().push(d);
    }
    println!("{:<16} {:>6} {:>16} {:>16} {:>16} {:>16} {:>10} {:>8}",
        "queue", "n", "first_start", "last_end", "span_ns", "sum_ns", "union_ns", "busy%");
    for (q, ds) in &qs {
        let iv: Vec<(f64, f64)> = ds.iter().map(|d| (d.start, d.end)).collect();
        let sum: f64 = ds.iter().map(|d| d.end - d.start).sum();
        let union = interval_union(&iv);
        let first = ds.iter().map(|d| d.start).fold(f64::INFINITY, f64::min);
        let last = ds.iter().map(|d| d.end).fold(f64::NEG_INFINITY, f64::max);
        println!("{:<16} {:>6} {:>16.1} {:>16.1} {:>16.1} {:>16.1} {:>10.1} {:>8}",
            q, ds.len(), first, last, last - first, sum, union, format!("{:.2}%", 100.0 * union / (last - first)));
        // Overlap / interleave evidence on this queue.
        let mut s: Vec<(f64, f64, &str)> = ds.iter().map(|d| (d.start, d.end, d.kernel.as_str())).collect();
        s.sort_by(|a, b| a.0.total_cmp(&b.0));
        let overlaps = (0..s.len() - 1)
            .filter(|i| s[*i + 1].0 < s[*i].1)
            .count();
        let gaps: Vec<(f64, &str, &str, f64, f64)> = (0..s.len() - 1)
            .map(|i| (s[i + 1].0 - s[i].1, s[i].2, s[i + 1].2, s[i].1, s[i + 1].0))
            .collect();
        let mut top: Vec<(f64, &str, &str, f64, f64)> = gaps.clone();
        top.sort_by(|a, b| b.0.total_cmp(&a.0));
        println!("  ordered-by-start: {} dispatches, {} start<prev-end overlaps, sum of inter-dispatch gaps {:.3} ms",
            s.len(), overlaps, gaps.iter().map(|g| g.0).filter(|g| *g > 0.).sum::<f64>() / 1e6);
        for (g, a, b, ae, bs) in top.iter().take(5) {
            println!("  gap {:>12.1} ns  after {} (end {:.1}) -> {} (start {:.1})", g, a, ae, b, bs);
        }
        // Contiguous bursts: runs of dispatches separated by < 1 ms of queue idle.
        // This is what a serialising queue looks like, and where a hand-off between
        // two requests shows up.
        let mut bursts: Vec<(f64, f64, usize, f64, String, String)> = Vec::new();
        for (st, en, k) in &s {
            match bursts.last_mut() {
                Some(b) if *st - b.1 < 1_000_000.0 => {
                    b.0 = b.0.min(*st);
                    b.1 = b.1.max(*en);
                    b.2 += 1;
                    b.3 += *en - *st;
                    b.5 = (*k).to_string();
                }
                _ => bursts.push((*st, *en, 1, *en - *st, (*k).to_string(), (*k).to_string())),
            }
        }
        println!("  contiguous bursts (split at gaps >= 1 ms): {}", bursts.len());
        for (st, en, n, dur, fk, lk) in &bursts {
            println!("  burst {:>16.1} -> {:>16.1} ns  {:>5} records  busy {:>11.3} ms  first {}  last {}",
                st, en, n, *dur / 1e6, fk, lk);
        }
    }

    // --- CSV ---------------------------------------------------------------------
    if let Some(c) = csv {
        let mut out = String::from(
            "kernel,family,dispatches,total_ms,mean_ms,p50_ms,min_ms,max_ms,first_start_ns,last_end_ns,share_of_total_pct,grids\n",
        );
        for r in &rows {
            out.push_str(&format!(
                "{},{},{},{:.6},{:.6},{:.6},{:.6},{:.6},{:.1},{:.1},{:.4},\"{}\"\n",
                r.kernel, r.fam, r.n, r.total / 1e6, r.mean / 1e6, r.p50 / 1e6,
                r.min / 1e6, r.max / 1e6, r.first, r.last, 100.0 * r.total / grand,
                r.grids.join(" "))
            );
        }
        std::fs::write(PathBuf::from(&c), out).map_err(|e| format!("{c}: {e}"))?;
        println!("\nwrote {c} ({} rows)", rows.len());
    }
    Ok(())
}
