//! irpf-peek — read one IRPF v2 bundle through ROCprofGUI's headless profile-core
//! and print the dispatch tables the apu-prof-20261203 capture record asks for.
//!
//!   cargo run --release -- <bundle.irpf> [out.csv] [flags]
//!
//! Everything printed here comes from `profile_core::irpf::summarize` and
//! `profile_core::project::load_input` (the same router the GUI/MCP use), plus a
//! raw walk of the bundle's own chunk records (`--raw`) — the library's record
//! parser is private, so the chunk scan is duplicated here instead of touching
//! the clone. Nothing is estimated: durations are the producer's own dispatch
//! start/end ticks; every derived figure (step cadence, KV bandwidth) prints the
//! arithmetic it used.
//!
//! Flags
//!   --top N            rows to print (default 20; the CSV always holds every kernel)
//!   --summary          also print the raw irpf::summarize JSON
//!   --window A:B       restrict every section to dispatches with A <= start <= B (ns)
//!   --window-anchor K  same, derived as [min start, max end] of kernel K
//!   --steps            step reconstruction (cadence from the timestamp series)
//!   --anchor K         kernel that marks the regime being reconstructed
//!   --per-step N       force N anchor dispatches per step instead of deriving the period
//!   --step N           which step to print in full (default: the middle one)
//!   --steps-csv PATH   write one row per reconstructed step
//!   --kv               KV-bandwidth arithmetic for the anchor kernel (SPAN_L1.md model)
//!   --positions N      KV positions per row (default 191971, the audited n_keys)
//!   --bytes-per-position N   default 2048 (2 planes x 1024 B)
//!   --dup N            duplicate-fetch factor (default 3, SPAN_L1.md §4)
//!   --lanes N          workgroup_size_x used to recover the row count from grid x (default 96)
//!   --expect-ms X      step period to compare against (default 192.7)
//!   --raw              scan chunk records: per family chunks, bytes, drops, queue ordinals
//!   --no-queues / --no-gaps   skip those sections
//!   --dump-kernel K[,K] --dump-out PATH   raw (start,end,grid) rows for those kernels

use profile_core::interval_union;
use profile_core::irpf;
use profile_core::model::{Capture, Dispatch};
use profile_core::project::load_input;

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::sync::Arc;

/// Kernel -> family. Hand-assigned from the 92 names the decode bundle carries
/// (the 52 names in `kernels.csv` plus the 40 the decode capture adds). Families:
/// attention / combine / moe / prefill_gemm / norm_conv / quantize / gemv (the
/// decode-time matrix-vector GEMMs) / lm_head / metadata / other.
fn family(kernel: &str) -> &'static str {
    match kernel {
        // attention: flash2 templates, the listed splits, the span splits, fallback
        "g16_ink_attn_split_listed" | "g16_ink_attn_split_listed_swa"
        | "g_attention_fallback_list" | "g_attention_fallback_list_v2"
        | "g_ink_attention_flash2_partial" | "g_ink_attention_flash2_partial_swa"
        | "g_ink_attention_flash2_swa" | "g_ink_attention_flash2_ts2"
        | "g_ink_attn_combine_listed_swa"
        | "g_ink_attn_split" | "g_ink_attn_split_span" | "g_ink_attn_split_span_l1"
        | "g_ink_attn_split_swa" | "g_ink_attn_split_swa_span" => "attention",
        // combine (explicit reduce/combine kernels of the attention and MoE paths)
        "g16_ink_attn_combine_listed" | "g_ink_attn_combine_l1"
        | "g_ink_attn_combine_l1_merge" | "g_moe_combine" | "g_moe_combine_sorted_lv" => "combine",
        // MoE (routing, scales, bucketing, expert GEMMs, both quant variants)
        "g_ink_moe_dn_nvfp4_w1_k1152_r4" | "g_ink_moe_gu_nvfp4_w1_k2304_r4"
        | "g_ink_moe_topk" | "g_moe_bucket" | "g_moe_gdn_nvfp4_k1152"
        | "g_moe_gdn_q8_0_k1152" | "g_moe_ggu_nvfp4_fused_sc_k2304"
        | "g_moe_gu_q8_0_fused_q8_k2304_r4" | "g_moe_ggu_q8_0_fused_k2304"
        | "g_moe_dn_q8_0_q8_k1152_r4" | "g_moe_route_tr_live" | "g_moe_wscale_lv" => "moe",
        // dense projection GEMMs (the prefill GEMM family)
        "g_gemm_f32_store" | "g_gemm_q8_0_store_m256" | "g_gemm_q8_0_store_m256_v2"
        | "g_ink_bf16_proj" | "g_ink_mix2" | "g_ink_mix3" | "g_ink_mix4" | "g_ink_mix5"
        | "g_gemm_f32_store_v2" => "prefill_gemm",
        // decode-time matrix-vector GEMMs (one-token rows, the other half of decode)
        k if k.starts_with("g_mv_") => "gemv",
        // norm + short-conv + q/r + KV-prep plumbing
        "g_ink_concat_rms" | "g_ink_concat_rms_lv" | "g_ink_qr_prep" | "g_ink_qr_prep_lv"
        | "g_ink_rms_norm_plane" | "g_ink_rms_norm_plane_lv" | "g_ink_rms_norm_plane_f16_lv"
        | "g_ink_rms_norm_q8"
        | "g_ink_sconv1_dyn_kv_prep_store" | "g_ink_sconv1_stat_add_c2304"
        | "g_ink_sconv1_stat_c2304" | "g_ink_sconv1_swa_kv_prep_store"
        | "g_ink_sconv_commit_c1024" | "g_ink_sconv_commit_c2304"
        | "g_ink_sconv_commit_kv_c1024" | "g_ink_sconv_stat_c1024"
        | "g_ink_sconv_stat_c2304" | "g_ink_sconvt_dyn_kv_prep_store"
        | "g_ink_sconvt_stat_add_c2304" | "g_ink_sconvt_stat_add_c2304_lv"
        | "g_ink_sconvt_swa_kv_prep_store" | "g_ink_kv_prep_store_swa_cur_lv"
        | "g_ink_swa_commit" | "g_ink_swa_fork_copy_all" => "norm_conv",
        // activation/weight quantization, row scaling and the LM head projections
        "g_head_mv_q8_p40" | "g_head_mv_t4_q8_p40" | "g_head_select" => "lm_head",
        "g_prep_q8_0_q4_0" | "g_quant_q8" | "g_row_scale_f16_live_lv"
        | "g_row_scale_f16_tiles" => "quantize",
        // control, copies, embedding, the importer's own launch-count pseudo-kernel
        "__command_launch_counts_0" => "metadata",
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

fn stats(mut v: Vec<f64>) -> (usize, f64, f64, f64) {
    // (n, mean, p50, max)
    if v.is_empty() {
        return (0usize, f64::NAN, f64::NAN, f64::NAN);
    }
    v.sort_by(|a, b| a.total_cmp(b));
    let n = v.len();
    let mean = v.iter().sum::<f64>() / n as f64;
    (n, mean, pct(&v, 0.50), *v.last().unwrap())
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

/// Per-kernel aggregation over a (possibly windowed) dispatch slice.
fn kernel_rows(ds: &[&Dispatch]) -> (Vec<Row>, f64) {
    let mut grouped: BTreeMap<&str, Vec<&Dispatch>> = BTreeMap::new();
    for d in ds {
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
    (rows, grand)
}

fn main() -> Result<(), String> {
    let argv: Vec<String> = std::env::args().skip(1).collect();
    let a = parse_args(&argv)?;
    let path = Path::new(&a.bundle);

    println!("bundle: {}", a.bundle);
    println!("bytes: {}", std::fs::metadata(path).map_err(|e| e.to_string())?.len());

    // --- structural summary straight from the bundle's records -------------------
    let summary = irpf::summarize(path)?;
    println!(
        "finalized={} sessions={} producers={} functions={} dispatchEvents={} queueEvents={} \
         executableTraces={} counterSamples={} dropped={:?} failedSessions={:?}",
        summary.finalized, summary.sessions, summary.producers.join(","), summary.functions,
        summary.dispatch_events, summary.queue_events, summary.executable_traces,
        summary.counter_samples,
        summary.truncated.iter().map(|t| format!("{}:{}", t.family, t.dropped)).collect::<Vec<_>>(),
        summary.failed_sessions.len(),
    );
    if a.summary {
        println!("\n== irpf::summarize ==");
        println!("{}", serde_json::to_string_pretty(&summary).map_err(|e| e.to_string())?);
    }

    // --- the capture the same crate builds from those records --------------------
    let cancelled = Arc::new(AtomicBool::new(false));
    let cap: Capture = load_input(path, cancelled)?;
    println!(
        "format={} unit={} origin={} start={:.1} end={:.1} span={:.1} ns",
        cap.format, cap.unit, cap.origin, cap.start, cap.end, cap.end - cap.start
    );
    println!(
        "dispatches={} codeObjects={} waves={} intervals={} counters={} eventCounters={} \
         hostCalls={} markers={} decoderEvents={}",
        cap.dispatches.len(), cap.code_objects.len(), cap.waves.len(), cap.intervals.len(),
        cap.counters.len(), cap.event_counters.len(), cap.host_calls.len(), cap.markers.len(),
        cap.decoder_events.len()
    );
    for w in &cap.warnings {
        println!("warning: {w}");
    }

    let all: Vec<&Dispatch> = cap.dispatches.iter().collect();
    let win: Vec<&Dispatch> = match resolve_window(&a, &all)? {
        Some((lo, hi)) => all.iter().copied().filter(|d| d.start >= lo && d.start <= hi).collect(),
        None => all.clone(),
    };
    if win.len() != all.len() {
        println!("window: {} of {} dispatch records", win.len(), all.len());
    }

    // --- per-kernel dispatch table ----------------------------------------------
    // The table and the CSV always cover the whole capture; --window scopes the
    // queue / gap / step / KV sections below.
    let (rows, grand) = kernel_rows(&all);
    println!(
        "\n== per-kernel ({} distinct kernels, {} records, {:.6} ms total) ==",
        rows.len(), win.len(), grand / 1e6
    );
    println!(
        "{:<34} {:<13} {:>6} {:>12} {:>10} {:>10} {:>10} {:>10} {:>8}",
        "kernel", "family", "n", "total_ms", "mean_ms", "p50_ms", "min_ms", "max_ms", "share"
    );
    for (i, r) in rows.iter().enumerate() {
        if i >= a.top {
            println!("... {} further kernels in the CSV", rows.len() - a.top);
            break;
        }
        println!(
            "{:<34} {:<13} {:>6} {:>12.3} {:>10.3} {:>10.3} {:>10.3} {:>10.3} {:>7.2}%",
            r.kernel, r.fam, r.n, r.total / 1e6, r.mean / 1e6, r.p50 / 1e6,
            r.min / 1e6, r.max / 1e6, 100.0 * r.total / grand
        );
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
        println!("{:<13} {:>6} records  {:>12.3} ms  {:>6.2}%", f, n, t / 1e6, 100.0 * t / grand);
    }

    // --- attention breakout: the decode kernel vs the prefill templates ----------
    println!("\n== attention, per kernel x grid ==");
    println!("{:<34} {:>14} {:>6} {:>12} {:>10} {:>10} {:>10} {:>16}",
        "kernel", "grid", "n", "total_ms", "mean_ms", "min_ms", "max_ms", "first_start");
    let mut ag: BTreeMap<(&str, &str), Vec<&Dispatch>> = BTreeMap::new();
    for r in &rows {
        if r.fam != "attention" {
            continue;
        }
        for d in win.iter().filter(|d| d.kernel == r.kernel) {
            ag.entry((r.kernel.as_str(), d.grid.as_str())).or_default().push(d);
        }
    }
    let mut agrows: Vec<(&str, &str, Vec<&Dispatch>)> =
        ag.into_iter().map(|((k, g), v)| (k, g, v)).collect();
    agrows.sort_by(|a, b| {
        let sa = a.2.iter().map(|d| d.end - d.start).sum::<f64>();
        let sb = b.2.iter().map(|d| d.end - d.start).sum::<f64>();
        sb.total_cmp(&sa)
    });
    for (k, g, v) in &agrows {
        let total: f64 = v.iter().map(|d| d.end - d.start).sum();
        let (n, mean, _p50, max) = stats(v.iter().map(|d| d.end - d.start).collect());
        let min = v.iter().map(|d| d.end - d.start).fold(f64::INFINITY, f64::min);
        println!("{:<34} {:>14} {:>6} {:>12.3} {:>10.3} {:>10.3} {:>10.3} {:>16.1}",
            k, g, n, total / 1e6, mean / 1e6, min / 1e6, max / 1e6,
            v.iter().map(|d| d.start).fold(f64::INFINITY, f64::min));
    }

    // --- raw chunk scan (families, chunk counts, queue ordinals, drops) ---------
    if a.raw {
        println!("\n== raw chunk scan (bundle records, not the import view) ==");
        raw_scan(path)?;
    }

    // --- per-queue ---------------------------------------------------------------
    if a.queues {
        println!("\n== per-queue ==");
        print_queues(&win);
    }

    // --- gaps --------------------------------------------------------------------
    if a.gaps {
        println!("\n== inter-dispatch gaps ({}) ==", if win.len() == all.len() { "whole capture".to_string() } else { "window".to_string() });
        print_gaps(&win);
    }

    // --- step reconstruction -----------------------------------------------------
    if a.steps {
        println!("\n== step reconstruction (anchor {}) ==", a.anchor);
        steps_report(&win, &a)?;
    }

    // --- KV bandwidth ------------------------------------------------------------
    if a.kv {
        println!("\n== KV bandwidth for {} ==", a.anchor);
        kv_report(&win, &a)?;
    }

    // --- CSV ---------------------------------------------------------------------
    if let Some(c) = a.csv.clone() {
        write_csv(&c, &rows, grand)?;
        println!("\nwrote {c} ({} rows)", rows.len());
    }

    // --- raw rows for named kernels (auditing aid) --------------------------------
    if !a.dump_kernels.is_empty() {
        let out = a.dump_out.clone().unwrap_or_else(|| "dispatches.csv".to_string());
        dump_kernels(&win, &a.dump_kernels, &out)?;
        println!("wrote {out}");
    }
    Ok(())
}

fn dump_kernels(ds: &[&Dispatch], kernels: &[String], out: &str) -> Result<(), String> {
    let mut buf = String::from("kernel,id,start_ns,end_ns,duration_ns,queue,grid\n");
    let mut rows: Vec<&Dispatch> = ds
        .iter()
        .copied()
        .filter(|d| kernels.iter().any(|k| k == &d.kernel))
        .collect();
    rows.sort_by(|a, b| a.start.total_cmp(&b.start));
    for d in rows {
        buf.push_str(&format!(
            "{},{},{:.1},{:.1},{:.1},{},\"{}\"\n",
            d.kernel, d.id, d.start, d.end, d.end - d.start, d.queue, d.grid
        ));
    }
    std::fs::write(PathBuf::from(out), buf).map_err(|e| format!("{out}: {e}"))
}

// ---------------------------------------------------------------------------
// arguments
// ---------------------------------------------------------------------------

const DEFAULT_ANCHOR: &str = "g_ink_attn_split_span_l1";

#[derive(Clone)]
struct Args {
    bundle: String,
    csv: Option<String>,
    top: usize,
    summary: bool,
    window: Option<(f64, f64)>,
    window_anchor: Option<String>,
    steps: bool,
    anchor: String,
    per_step: Option<usize>,
    step: Option<usize>,
    steps_csv: Option<String>,
    kv: bool,
    positions: usize,
    bpp: usize,
    dup: usize,
    lanes: usize,
    expect_ms: f64,
    raw: bool,
    queues: bool,
    gaps: bool,
    dump_kernels: Vec<String>,
    dump_out: Option<String>,
}

fn sv(argv: &[String], i: usize, flag: &str) -> Result<String, String> {
    argv.get(i + 1).cloned().ok_or_else(|| format!("{flag}: missing value"))
}
fn un(argv: &[String], i: usize, flag: &str) -> Result<usize, String> {
    sv(argv, i, flag)?.parse::<usize>().map_err(|e| format!("{flag}: {e}"))
}
fn fnv(argv: &[String], i: usize, flag: &str) -> Result<f64, String> {
    sv(argv, i, flag)?.parse::<f64>().map_err(|e| format!("{flag}: {e}"))
}

fn parse_args(argv: &[String]) -> Result<Args, String> {
    if argv.is_empty() {
        return Err("usage: irpf-peek <bundle.irpf> [out.csv] [flags] (see file header)".into());
    }
    let mut a = Args {
        bundle: String::new(),
        csv: None,
        top: 20,
        summary: false,
        window: None,
        window_anchor: None,
        steps: false,
        anchor: DEFAULT_ANCHOR.to_string(),
        per_step: None,
        step: None,
        steps_csv: None,
        kv: false,
        positions: 191_971,
        bpp: 2048,
        dup: 3,
        lanes: 96,
        expect_ms: 192.7,
        raw: false,
        queues: true,
        gaps: true,
        dump_kernels: Vec::new(),
        dump_out: None,
    };
    let mut i = 0usize;
    while i < argv.len() {
        let f = argv[i].as_str();
        match f {
            "--top" => { a.top = un(argv, i, f)?; i += 2; }
            "--summary" => { a.summary = true; i += 1; }
            "--window" => {
                let v = sv(argv, i, f)?;
                let (a1, b1) = v.split_once(':').ok_or("--window: want A:B (ns)")?;
                a.window = Some((a1.parse().map_err(|e| format!("--window: {e}"))?,
                                 b1.parse().map_err(|e| format!("--window: {e}"))?));
                i += 2;
            }
            "--window-anchor" => { a.window_anchor = Some(sv(argv, i, f)?); i += 2; }
            "--steps" => { a.steps = true; i += 1; }
            "--anchor" => { a.anchor = sv(argv, i, f)?; i += 2; }
            "--per-step" => { a.per_step = Some(un(argv, i, f)?); i += 2; }
            "--step" => { a.step = Some(un(argv, i, f)?); i += 2; }
            "--steps-csv" => { a.steps_csv = Some(sv(argv, i, f)?); i += 2; }
            "--kv" => { a.kv = true; i += 1; }
            "--positions" => { a.positions = un(argv, i, f)?; i += 2; }
            "--bytes-per-position" => { a.bpp = un(argv, i, f)?; i += 2; }
            "--dup" => { a.dup = un(argv, i, f)?; i += 2; }
            "--lanes" => { a.lanes = un(argv, i, f)?; i += 2; }
            "--expect-ms" => { a.expect_ms = fnv(argv, i, f)?; i += 2; }
            "--raw" => { a.raw = true; i += 1; }
            "--no-queues" => { a.queues = false; i += 1; }
            "--no-gaps" => { a.gaps = false; i += 1; }
            "--dump-kernel" => {
                a.dump_kernels = sv(argv, i, f)?.split(',').map(|s| s.trim().to_string()).collect();
                i += 2;
            }
            "--dump-out" => { a.dump_out = Some(sv(argv, i, f)?); i += 2; }
            _ if f.starts_with("--") => return Err(format!("unknown flag {f}")),
            _ => {
                if a.bundle.is_empty() {
                    a.bundle = f.to_string();
                } else if a.csv.is_none() {
                    a.csv = Some(f.to_string());
                } else {
                    return Err(format!("unexpected argument {f}"));
                }
                i += 1;
            }
        }
    }
    Ok(a)
}

/// Window resolution: an explicit `--window`, else the [min start, max end] of
/// `--window-anchor` (defaulting to the steps/kv anchor when either is asked
/// for), else the whole capture. The per-kernel table and the CSV always cover
/// the whole capture; the window scopes queue/gap/step/KV sections.
fn resolve_window(a: &Args, all: &[&Dispatch]) -> Result<Option<(f64, f64)>, String> {
    if let Some(w) = a.window {
        return Ok(Some(w));
    }
    let anchor = match &a.window_anchor {
        Some(k) => Some(k.clone()),
        None if (a.steps || a.kv) && !a.anchor.is_empty() => Some(a.anchor.clone()),
        None => None,
    };
    match anchor {
        Some(k) => {
            let (mut lo, mut hi, mut n) = (f64::INFINITY, f64::NEG_INFINITY, 0usize);
            for d in all {
                if d.kernel == k {
                    lo = lo.min(d.start);
                    hi = hi.max(d.end);
                    n += 1;
                }
            }
            if n == 0 {
                return Err(format!("--window-anchor {k}: no dispatch records"));
            }
            Ok(Some((lo, hi)))
        }
        None => Ok(None),
    }
}

fn write_csv(path: &str, rows: &[Row], grand: f64) -> Result<(), String> {
    let mut out = String::from(
        "kernel,family,dispatches,total_ms,mean_ms,p50_ms,min_ms,max_ms,first_start_ns,last_end_ns,share_of_total_pct,grids\n",
    );
    for r in rows {
        out.push_str(&format!(
            "{},{},{},{:.6},{:.6},{:.6},{:.6},{:.6},{:.1},{:.1},{:.4},\"{}\"\n",
            r.kernel, r.fam, r.n, r.total / 1e6, r.mean / 1e6, r.p50 / 1e6,
            r.min / 1e6, r.max / 1e6, r.first, r.last, 100.0 * r.total / grand,
            r.grids.join(" ")
        ));
    }
    std::fs::write(PathBuf::from(path), out).map_err(|e| format!("{path}: {e}"))
}

// ---------------------------------------------------------------------------
// per-queue / gaps
// ---------------------------------------------------------------------------

fn print_queues(ds: &[&Dispatch]) {
    let mut qs: BTreeMap<&str, Vec<&Dispatch>> = BTreeMap::new();
    for d in ds {
        qs.entry(&d.queue).or_default().push(d);
    }
    println!("{:<16} {:>7} {:>16} {:>16} {:>16} {:>16} {:>16} {:>9} {:>9}",
        "queue", "n", "first_start", "last_end", "span_ns", "sum_ns", "union_ns", "busy%", "overlaps");
    for (q, ds) in &qs {
        let iv: Vec<(f64, f64)> = ds.iter().map(|d| (d.start, d.end)).collect();
        let sum: f64 = ds.iter().map(|d| d.end - d.start).sum();
        let union = interval_union(&iv);
        let first = ds.iter().map(|d| d.start).fold(f64::INFINITY, f64::min);
        let last = ds.iter().map(|d| d.end).fold(f64::NEG_INFINITY, f64::max);
        let mut s: Vec<(f64, f64)> = ds.iter().map(|d| (d.start, d.end)).collect();
        s.sort_by(|a, b| a.0.total_cmp(&b.0));
        let overlaps = (0..s.len().saturating_sub(1))
            .filter(|i| s[*i + 1].0 < s[*i].1)
            .count();
        println!("{:<16} {:>7} {:>16.1} {:>16.1} {:>16.1} {:>16.1} {:>16.1} {:>8.2}% {:>9}",
            q, ds.len(), first, last, last - first, sum, union,
            if last > first { 100.0 * union / (last - first) } else { 0.0 }, overlaps);
        // The five largest busy bursts (split at queue idle >= 1 ms), not all of them.
        let mut bursts: Vec<(f64, f64, usize, f64)> = Vec::new();
        for (st, en) in &s {
            match bursts.last_mut() {
                Some(b) if *st - b.1 < 1_000_000.0 => {
                    b.0 = b.0.min(*st);
                    b.1 = b.1.max(*en);
                    b.2 += 1;
                    b.3 += *en - *st;
                }
                _ => bursts.push((*st, *en, 1, *en - *st)),
            }
        }
        println!("  {} dispatches, {} distinct busy bursts (>=1 ms idle splits), {} overlapping pairs",
            ds.len(), bursts.len(), overlaps);
        let mut top = bursts.clone();
        top.sort_by(|a, b| b.3.total_cmp(&a.3));
        for (st, en, n, dur) in top.iter().take(5) {
            println!("  burst {st:>16.1} -> {en:>16.1} ns  {n:>6} records  busy {:>12.3} ms", dur / 1e6);
        }
    }
}

fn print_gaps(ds: &[&Dispatch]) {
    let mut s: Vec<(f64, f64, &str)> = ds.iter().map(|d| (d.start, d.end, d.kernel.as_str())).collect();
    s.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut gaps: Vec<f64> = Vec::with_capacity(s.len());
    let mut running_end = f64::NEG_INFINITY;
    let mut _running_kernel = String::new();
    for (st, en, k) in &s {
        if running_end > f64::NEG_INFINITY && *st >= running_end {
            gaps.push(*st - running_end);
        }
        if *en > running_end {
            running_end = *en;
            _running_kernel = k.to_string();
        }
    }
    let lo = s.iter().map(|d| d.0).fold(f64::INFINITY, f64::min);
    let hi = s.iter().map(|d| d.1).fold(f64::NEG_INFINITY, f64::max);
    let sum: f64 = ds.iter().map(|d| d.end - d.start).sum();
    let union = interval_union(&s.iter().map(|d| (d.0, d.1)).collect::<Vec<(f64, f64)>>());
    println!(
        "coverage: span {:.6} ms, dispatched {:.6} ms, union {:.6} ms, not-a-dispatch {:.6} ms ({:.4}% of span)",
        (hi - lo) / 1e6, sum / 1e6, union / 1e6, (hi - lo - union) / 1e6,
        if hi > lo { 100.0 * (hi - lo - union) / (hi - lo) } else { 0.0 }
    );
    let total: f64 = gaps.iter().sum();
    let mut g = gaps.clone();
    g.sort_by(|a, b| a.total_cmp(b));
    let buckets: [(&str, f64, f64); 8] = [
        ("< 1 us", 0.0, 1e3), ("< 10 us", 1e3, 1e4), ("< 100 us", 1e4, 1e5),
        ("< 1 ms", 1e5, 1e6), ("< 10 ms", 1e6, 1e7), ("< 100 ms", 1e7, 1e8),
        ("< 1 s", 1e8, 1e9), (">= 1 s", 1e9, f64::INFINITY),
    ];
    println!("{} inter-dispatch gaps, total {total:.1} ns ({:.6} ms)", gaps.len(), total / 1e6);
    if !gaps.is_empty() {
        println!("min {:.1} ns  p1 {:.1}  p50 {:.1}  p90 {:.1}  p99 {:.1}  max {:.1} ns",
            g[0], pct(&g, 0.01), pct(&g, 0.50), pct(&g, 0.90), pct(&g, 0.99), g[g.len() - 1]);
    }
    for (label, lo, hi) in buckets {
        let n = g.iter().filter(|x| **x >= lo && **x < hi).count();
        let t: f64 = g.iter().filter(|x| **x >= lo && **x < hi).sum();
        println!("  {:>8}: {:>7} gaps  {:>14.1} ns  {:>6.2}% of idle", label, n, t,
            if total > 0.0 { 100.0 * t / total } else { 0.0 });
    }
    let mut top: Vec<(f64, &str, f64, &str, f64)> = (0..s.len().saturating_sub(1))
        .map(|i| (s[i + 1].0 - s[i].1, s[i].2, s[i].1, s[i + 1].2, s[i + 1].0))
        .filter(|g| g.0 > 0.0)
        .collect();
    top.sort_by(|a, b| b.0.total_cmp(&a.0));
    for (gp, a, ae, b, bs) in top.iter().take(5) {
        println!("  largest gap {gp:>14.1} ns  after {a} (end {ae:.1}) -> {b} (start {bs:.1})");
    }
}

// ---------------------------------------------------------------------------
// raw chunk scan
// ---------------------------------------------------------------------------
//
// profile-core's own record parser (`irpf::parse_records`) is private, so the
// chunk walk is duplicated here against the documented v2 layout (24-byte file
// header, 104-byte record header: record_length@0, payload_length@8,
// session_id@16, stream_id@24, rec_header_length@56, content_type_length@60,
// name_length@64, physical_device_ordinal@68, queue_ordinal@72,
// chunk_flags@80, dropped_record_count@88, session_status_code@96,
// record_type@100). This is the only way to ask the bundle how many queues the
// queue-events family spans: the import view counts queue events but does not
// import them. No library source was modified.

const RAW_MAGIC: u32 = 0x4650_5249;
const RAW_FILE_HEADER_LEN: usize = 24;
const RAW_RECORD_HEADER_LEN: usize = 104;
const RAW_RECORD_TYPE_CHUNK: u16 = 2;
const RAW_CONTENT_PREFIX: &str = "application/vnd.iree.hal.profile.";
const RAW_FLAG_TRUNCATED: u64 = 1 << 0;

fn ru16(d: &[u8], at: usize) -> Option<u16> {
    d.get(at..at + 2).map(|b| u16::from_le_bytes([b[0], b[1]]))
}
fn ru32(d: &[u8], at: usize) -> Option<u32> {
    d.get(at..at + 4).map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
}
fn ru64(d: &[u8], at: usize) -> Option<u64> {
    d.get(at..at + 8).map(|b| u64::from_le_bytes([b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7]]))
}

struct ChunkAgg {
    record_type: u16,
    family: String,
    chunks: usize,
    payload_bytes: u64,
    dropped: u64,
    truncated: usize,
    queues: BTreeSet<u32>,
    streams: BTreeSet<u64>,
}

fn raw_scan(path: &Path) -> Result<(), String> {
    let data = std::fs::read(path).map_err(|e| format!("{path:?}: {e}"))?;
    if ru32(&data, 0) != Some(RAW_MAGIC) {
        return Err("raw: missing IRPF magic".into());
    }
    if (ru32(&data, 8).unwrap_or(0) as usize) < RAW_FILE_HEADER_LEN {
        return Err("raw: file header shorter than 24 bytes".into());
    }
    let header_len = ru32(&data, 8).ok_or("raw: short file header")? as usize;
    let file_len = ru64(&data, 16).ok_or("raw: short file header")? as usize;
    if file_len == 0 || file_len > data.len() {
        return Err("raw: declared file length outside the bytes (unfinalized?)".into());
    }
    println!(
        "raw: magic IRPF v{}.{}, header {header_len} B, declared length {file_len} B (file {} B)",
        ru16(&data, 4).unwrap_or(0), ru16(&data, 6).unwrap_or(0), data.len()
    );
    let logical = &data[..file_len];
    let mut agg: BTreeMap<(u16, String), ChunkAgg> = BTreeMap::new();
    let mut pos = header_len;
    let mut records = 0usize;
    while pos < logical.len() {
        let record_length = ru64(logical, pos).ok_or("raw: truncated record header")? as usize;
        let payload_length = ru64(logical, pos + 8).ok_or("raw: truncated")? as usize;
        let rec_header_length = ru32(logical, pos + 56).ok_or("raw: truncated")? as usize;
        let content_type_length = ru32(logical, pos + 60).ok_or("raw: truncated")? as usize;
        let name_length = ru32(logical, pos + 64).ok_or("raw: truncated")? as usize;
        let queue_ordinal = ru32(logical, pos + 72).ok_or("raw: truncated")?;
        let stream_id = ru64(logical, pos + 24).ok_or("raw: truncated")?;
        let chunk_flags = ru64(logical, pos + 80).ok_or("raw: truncated")?;
        let dropped = ru64(logical, pos + 88).ok_or("raw: truncated")?;
        let record_type = ru16(logical, pos + 100).ok_or("raw: truncated")?;
        if rec_header_length < RAW_RECORD_HEADER_LEN || record_length < RAW_RECORD_HEADER_LEN {
            return Err(format!("raw: bad record header at {pos}"));
        }
        let contents = rec_header_length + content_type_length + name_length + payload_length;
        if record_length < contents {
            return Err(format!("raw: record at {pos} shorter than its contents"));
        }
        let end = pos.checked_add(record_length).ok_or("raw: overflow")?;
        if end > logical.len() {
            return Err(format!("raw: record at {pos} extends past the file"));
        }
        let ct_start = pos + rec_header_length;
        let name_start = ct_start + content_type_length;
        let _payload_start = name_start + name_length;
        let content_type = std::str::from_utf8(&logical[ct_start..name_start])
            .map_err(|_| "raw: content type is not UTF-8")?;
        let family = content_type.strip_prefix(RAW_CONTENT_PREFIX).unwrap_or(content_type);
        let e = agg.entry((record_type, family.to_string())).or_insert(ChunkAgg {
            record_type,
            family: family.to_string(),
            chunks: 0,
            payload_bytes: 0,
            dropped: 0,
            truncated: 0,
            queues: BTreeSet::new(),
            streams: BTreeSet::new(),
        });
        e.chunks += 1;
        e.payload_bytes += payload_length as u64;
        e.dropped += dropped;
        if chunk_flags & RAW_FLAG_TRUNCATED != 0 {
            e.truncated += 1;
        }
        if record_type == RAW_RECORD_TYPE_CHUNK {
            e.queues.insert(queue_ordinal);
            e.streams.insert(stream_id);
        }
        records += 1;
        pos = end;
    }
    println!("raw: {records} records");
    println!("{:<4} {:<22} {:>8} {:>14} {:>10} {:>10} {:>7} {:>8}  queues",
        "type", "family", "records", "payload_B", "dropped", "trunc", "queues", "streams");
    let mut rows: Vec<&ChunkAgg> = agg.values().collect();
    rows.sort_by(|a, b| (a.record_type, &a.family).cmp(&(b.record_type, &b.family)));
    for r in rows {
        let qs: Vec<String> = r.queues.iter().map(|q| {
            if *q == u32::MAX { "none".to_string() } else { format!("{q}") }
        }).collect();
        println!("{:<4} {:<22} {:>8} {:>14} {:>10} {:>10} {:>7} {:>8}  {}",
            r.record_type, r.family, r.chunks, r.payload_bytes, r.dropped, r.truncated,
            r.queues.len(), r.streams.len(), qs.join(","));
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// step reconstruction
// ---------------------------------------------------------------------------
//
// A step is reconstructed from the timestamp series, not from a model:
//   1. take the anchor kernel's dispatch starts (the kernel that marks the
//      regime being reconstructed),
//   2. if --per-step is not given, derive how many anchor launches make one
//      step from the periodicity of the anchor inter-start series: for each
//      candidate k, the mean |d[i]-d[i+k]| normalised by mean(d) — the true k
//      reproduces its own spacing pattern,
//   3. cut the stream at every k-th anchor start; each segment is one step,
//      and the period is the median distance between consecutive cut points.

#[derive(Clone)]
struct StepSeg {
    start: f64,
    end: f64,
    n: usize,
    sum: f64,
    gaps: Vec<f64>,
    anchor: Vec<(f64, f64, String)>,
    next_gap: f64,
}

fn detect_per_step(starts: &[f64], max_k: usize) -> Vec<(usize, f64)> {
    let n = starts.len();
    if n < 4 {
        return vec![(1, f64::NAN)];
    }
    let d: Vec<f64> = (1..n).map(|i| starts[i] - starts[i - 1]).collect();
    let mean = d.iter().sum::<f64>() / d.len() as f64;
    let mut v: Vec<(usize, f64)> = (1..=max_k.min(n / 2))
        .map(|k| {
            let mad = (0..(d.len() - k))
                .map(|i| (d[i] - d[i + k]).abs())
                .sum::<f64>()
                / ((d.len() - k) as f64 * mean);
            (k, mad)
        })
        .collect();
    v.sort_by(|a, b| a.1.total_cmp(&b.1));
    v.truncate(5);
    v
}

fn build_steps(
    win: &[&Dispatch],
    anchor: &str,
    per_step: Option<usize>,
) -> Result<(Vec<StepSeg>, usize, Vec<(usize, f64)>), String> {
    let mut s: Vec<&Dispatch> = win.to_vec();
    s.sort_by(|a, b| a.start.total_cmp(&b.start).then(a.end.total_cmp(&b.end)));
    let anch: Vec<&Dispatch> = s.iter().copied().filter(|d| d.kernel == anchor).collect();
    if anch.is_empty() {
        return Err(format!("anchor {anchor}: no dispatch records in this window"));
    }
    let starts: Vec<f64> = anch.iter().map(|d| d.start).collect();
    let (k, cands) = match per_step {
        Some(k) if k > 0 => (k, Vec::new()),
        _ => {
            let c = detect_per_step(&starts, 64);
            (c[0].0, c)
        }
    };
    let groups: Vec<&[&Dispatch]> = anch.chunks(k).filter(|c| c.len() == k).collect();
    if groups.len() < 2 {
        return Err(format!("anchor {anchor}: {} records, fewer than 2 full groups of {k}", anch.len()));
    }
    let bounds: Vec<f64> = groups.iter().map(|g| g[0].start).collect();
    let window_end = s.iter().map(|d| d.end).fold(f64::NEG_INFINITY, f64::max);
    let mut segs: Vec<StepSeg> = Vec::with_capacity(bounds.len());
    for (i, &b) in bounds.iter().enumerate() {
        let stop = if i + 1 < bounds.len() {
            bounds[i + 1]
        } else {
            s.iter().map(|d| d.end).fold(f64::NEG_INFINITY, f64::max)
        };
        let mut seg = StepSeg {
            start: b,
            end: b,
            n: 0,
            sum: 0.0,
            gaps: Vec::new(),
            anchor: Vec::new(),
            next_gap: 0.0,
        };
        let mut prev_end = f64::NEG_INFINITY;
        for d in s.iter() {
            if d.start < b {
                continue;
            }
            if d.start >= stop && i + 1 < bounds.len() {
                break;
            }
            seg.n += 1;
            seg.sum += d.end - d.start;
            seg.end = seg.end.max(d.end);
            if prev_end > f64::NEG_INFINITY && d.start >= prev_end {
                seg.gaps.push(d.start - prev_end);
            }
            prev_end = prev_end.max(d.end);
            if d.kernel == anchor {
                seg.anchor.push((d.start, d.end, d.grid.clone()));
            }
        }
        seg.next_gap = if i + 1 < bounds.len() { bounds[i + 1] - seg.end } else { 0.0 };
        segs.push(seg);
    }
    let _ = window_end;
    Ok((segs, k, cands))
}

fn steps_report(win: &[&Dispatch], a: &Args) -> Result<(), String> {
    let (segs, k, cands) = build_steps(win, &a.anchor, a.per_step)?;
    println!("anchor {} : {} dispatch records in window", a.anchor,
        win.iter().filter(|d| d.kernel == a.anchor).count());
    match a.per_step {
        Some(n) => println!("anchor dispatches per step: {n} (--per-step)"),
        None => {
            println!("anchor dispatches per step: {k} (derived; candidates k/normalised-MAD: {})",
                cands.iter().map(|(k, m)| format!("{k}:{m:.4}")).collect::<Vec<_>>().join(" "));
        }
    }
    let n_steps = segs.len();
    let starts: Vec<f64> = segs.iter().map(|s| s.start).collect();
    let periods: Vec<f64> = (1..starts.len()).map(|i| starts[i] - starts[i - 1]).collect();
    let (pn, pmean, p50, pmax) = stats(periods.clone());
    let pmin = periods.iter().fold(f64::INFINITY, |a: f64, &b| a.min(b));
    let p90 = pct(&{ let mut v = periods.clone(); v.sort_by(|a, b| a.total_cmp(b)); v }, 0.90);
    let (sn, smean, s50, smax) = stats(segs.iter().map(|s| s.n).map(|v| v as f64).collect());
    let (dn, dmean, d50, dmax) = stats(segs.iter().map(|s| s.sum).collect());
    let (gn, gmean, g50, gmax) =
        stats(segs.iter().flat_map(|s| s.gaps.iter().copied()).collect::<Vec<f64>>());
    println!("steps: {n_steps}");
    println!("window: {:.1} .. {:.1} ns (span {:.6} ms); span/steps {:.6} ms",
        segs[0].start, segs[n_steps - 1].end,
        (segs[n_steps - 1].end - segs[0].start) / 1e6,
        (segs[n_steps - 1].end - segs[0].start) / (n_steps - 1) as f64 / 1e6);
    println!("step period (ns): n {pn} min {pmin:.1} p50 {p50:.1} p90 {p90:.1} max {pmax:.1} mean {pmean:.1}");
    println!(
        "  -> {:.6} ms/step   expected {:.6} ms   delta {:+.6} ms ({:+.3}%)",
        p50 / 1e6, a.expect_ms, p50 / 1e6 - a.expect_ms,
        100.0 * (p50 / 1e6 - a.expect_ms) / a.expect_ms
    );
    println!("per-step dispatch records: n {sn} mean {smean:.1} p50 {s50:.0} max {smax:.0}");
    println!("per-step summed dispatch duration (ms): n {dn} mean {:.6} p50 {:.6} max {:.6}",
        dmean / 1e6, d50 / 1e6, dmax / 1e6);
    println!("per-step inter-dispatch gap (ns): n {gn} mean {gmean:.1} p50 {g50:.1} max {gmax:.1}");
    println!("per-step gap to next step (ns): {}", {
        let mut v: Vec<f64> = segs.iter().map(|s| s.next_gap).collect();
        v.pop();
        let (n, mean, p50, max) = stats(v);
        format!("n {n} mean {mean:.1} p50 {p50:.1} max {max:.1}")
    });
    // per-kernel composition per step
    let idx = a.step.unwrap_or(n_steps / 2).min(n_steps - 1);
    let seg = &segs[idx];
    println!("\n-- step {idx} of {n_steps}: start {:.1} end {:.1} span {:.6} ms, {} records, \
              summed {:.6} ms, {:.2}% busy",
        seg.start, seg.end, (seg.end - seg.start) / 1e6, seg.n, seg.sum / 1e6,
        100.0 * seg.sum / (seg.end - seg.start));
    let (srows, _stotal) = kernel_rows(&win.iter().filter(|d| d.start >= seg.start && d.start < seg.end).copied().collect::<Vec<_>>());
    println!("   {:<34} {:<13} {:>6} {:>12} {:>10}", "kernel", "family", "n", "total_ms", "mean_ms");
    for r in srows.iter().take(a.top) {
        println!("   {:<34} {:<13} {:>6} {:>12.6} {:>10.6}", r.kernel, r.fam, r.n, r.total / 1e6, r.mean / 1e6);
    }
    println!("   -- anchor dispatches in this step --");
    for (st, en, g) in &seg.anchor {
        println!("   {:<34} start {:>16.1} end {:>16.1} dur {:>10.6} ms  grid {g}",
            a.anchor, st, en, (en - st) / 1e6);
    }
    println!("   -- first 6 and largest 3 intra-step gaps --");
    let mut gs: Vec<f64> = seg.gaps.clone();
    gs.sort_by(|a, b| a.total_cmp(b));
    for g in seg.gaps.iter().take(6) {
        println!("   gap {g:>14.1} ns");
    }
    for g in gs.iter().rev().take(3) {
        println!("   max gap {g:>13.1} ns");
    }
    if let Some(p) = &a.steps_csv {
        let mut out = String::from(
            "index,start_ns,end_ns,span_ms,records,sum_ms,busy_pct,gap_min_ms,gap_p50_ms,gap_mean_ms,gap_max_ms,gap_to_next_ms\n",
        );
        for (i, s) in segs.iter().enumerate() {
            let mut gs2 = s.gaps.clone();
            gs2.sort_by(|a, b| a.total_cmp(b));
            out.push_str(&format!(
                "{i},{:.1},{:.1},{:.6},{},{:.6},{:.4},{:.6},{},{:.6},{:.6},{:.6}\n",
                s.start, s.end, (s.end - s.start) / 1e6, s.n, s.sum / 1e6,
                100.0 * s.sum / (s.end - s.start),
                if gs2.is_empty() { 0.0 } else { gs2[0] / 1e6 },
                if gs2.is_empty() { "NaN".to_string() } else { format!("{:.6}", pct(&gs2, 0.50) / 1e6) },
                if gs2.is_empty() { 0.0 } else { gs2.iter().sum::<f64>() / gs2.len() as f64 / 1e6 },
                if gs2.is_empty() { 0.0 } else { gs2[gs2.len() - 1] / 1e6 },
                s.next_gap / 1e6
            ));
        }
        std::fs::write(PathBuf::from(p), out).map_err(|e| format!("{p}: {e}"))?;
        println!("wrote {p} ({} steps)", segs.len());
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// KV bandwidth
// ---------------------------------------------------------------------------
//
// Model (tools/c2/apu-attn-readpath-20261203/SPAN_L1.md §3/§5, audited ISA):
// grid (spans, 8, 256) workgroups of `lanes` 96 -> global x = spans * 96, so
// rows = grid_x / lanes; each row's KV for one layer visit is
// `positions` x `bytes_per_position` (2 planes x 1024 B); the three waves of a
// workgroup issue byte-identical KV addresses, so `dup` = 3 requests per
// unique byte.

fn kv_report(win: &[&Dispatch], a: &Args) -> Result<(), String> {
    let anch: Vec<&Dispatch> = win.iter().filter(|d| d.kernel == a.anchor).copied().collect();
    if anch.is_empty() {
        return Err(format!("anchor {} has no dispatch records in this window", a.anchor));
    }
    let (segs, k, _) = build_steps(win, &a.anchor, a.per_step)?;
    println!("model: rows = grid_x / lanes({lanes}); bytes/row/visit = positions({positions}) x \
              bytes_per_position({bpp}); duplicate-fetch factor {dup}",
        lanes = a.lanes, positions = a.positions, bpp = a.bpp, dup = a.dup);
    let mut by_grid: BTreeMap<&str, Vec<f64>> = BTreeMap::new();
    for d in &anch {
        by_grid.entry(d.grid.as_str()).or_default().push(d.end - d.start);
    }
    println!("{:<16} {:>6} {:>10} {:>6} {:>13} {:>13} {:>18} {:>12} {:>12}",
        "grid", "rows", "items", "n", "mean_ms", "total_ms", "unique_B", "unique GB/s", "dup GB/s");
    let mut total_time = 0.0f64;
    let mut total_unique = 0.0f64;
    let mut total_dup = 0.0f64;
    for (g, durs) in &by_grid {
        let gx: f64 = g.split('×').next().and_then(|s| s.trim().parse().ok()).unwrap_or(0.0);
        let rows = if a.lanes > 0 { gx / a.lanes as f64 } else { 0.0 };
        let total: f64 = durs.iter().sum();
        let (n, mean, _p50, _max) = stats(durs.clone());
        let per = rows * a.positions as f64 * a.bpp as f64;
        println!("{:<16} {:>6.0} {:>10} {:>6} {:>13.6} {:>13.6} {:>18.1} {:>12.3} {:>12.3}",
            g, rows, work_items(g).map(|v| v.to_string()).unwrap_or_else(|| "-".into()),
            n, mean / 1e6, total / 1e6, per,
            if total > 0.0 { per * n as f64 / total } else { f64::NAN },
            if total > 0.0 { per * n as f64 * a.dup as f64 / total } else { f64::NAN });
        total_time += total;
        total_unique += per * n as f64;
        total_dup += per * n as f64 * a.dup as f64;
    }
    println!("total for {} over the window: {} dispatches, {:.6} ms, unique {:.1} B, dup {:.1} B",
        a.anchor, anch.len(), total_time / 1e6, total_unique, total_dup);
    println!("effective bandwidth, unique bytes: {:.3} GB/s  ({:.0} B / {:.6} s)",
        total_unique / (total_time / 1e3), total_unique, total_time / 1e3);
    println!("effective bandwidth, x{} duplicate fetches: {:.3} GB/s",
        a.dup, total_dup / (total_time / 1e3));
    println!("per step ({k} anchor dispatches/step, {} steps): {:.6} ms, {:.1} unique B, {:.1} B with dup",
        segs.len(), total_time / segs.len() as f64 / 1e6, total_unique / segs.len() as f64,
        total_dup / segs.len() as f64);
    Ok(())
}
