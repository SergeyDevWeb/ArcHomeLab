"""Apply the ArcHomeLab B60 and mainline GGUF adaptation to the pinned source."""
from pathlib import Path


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f'Expected {count} matches for {old!r}, found {text.count(old)}')
    return text.replace(old, new)


runner = Path('zig/src/families/inkling2/xpu_main.zig')
source = replace(runner.read_text(), 'ze.Gpu.open(0xe223)', 'ze.Gpu.open(0xe211)', count=2)
source = replace(source, 'return m.doc.getTensor(name) orelse {', '''return m.doc.getTensor(name) orelse mainlineTensor(&m.doc, name) orelse {''')
source = replace(source, 'fn metaInt(doc:', '''// These names changed in the upstream llama.cpp layout. The tensors retain their bytes.
fn mainlineTensor(doc: *const gguf.Document, name: []const u8) ?gguf.Tensor {
    const start = std.mem.indexOf(u8, name, ".loop_") orelse return null;
    const rest = name[start + ".loop_".len ..];
    const end = std.mem.indexOfScalar(u8, rest, '_') orelse return null;
    const part = rest[0..end];
    const control = if (std.mem.eql(u8, part, "attn")) "q"
        else if (std.mem.eql(u8, part, "mlp")) "ffn" else part;
    var buf: [96]u8 = undefined;
    const renamed = std.fmt.bufPrint(&buf, "{s}.loop_{s}_ctrl{s}", .{ name[0..start], control, rest[end..] }) catch return null;
    return doc.getTensor(renamed);
}

fn mainlineQuery(d: *Dev, m: *const Model, columns: [2]usize) !*anyopaque {
    const col_size = C * @sizeOf(f32);
    var buf: [(CORE1 - CORE0) * 2 * col_size]u8 = undefined;
    for (CORE0..CORE1) |ip| {
        const t = try m.t("blk.{d}.loop_msg_query.weight", .{ip});
        if (t.kind != .f32 or t.shape[0] != C or t.shape[1] != 4 or t.bytes.len != 4 * col_size)
            return error.UnexpectedShape;
        for (columns, 0..) |column, j| {
            const dest = ((ip - CORE0) * 2 + j) * col_size;
            const src = column * col_size;
            @memcpy(buf[dest..][0..col_size], t.bytes[src..][0..col_size]);
        }
    }
    return d.upload(&buf);
}

fn modelMeta(doc: *const gguf.Document, key: []const u8) ?gguf.Value {
    if (doc.get(key)) |value| return value;
    if (!std.mem.startsWith(u8, key, "inkling2.")) return null;
    const old = key["inkling2.".len..];
    const new = if (std.mem.eql(u8, old, "num_loops")) "loop.count"
        else if (std.mem.eql(u8, old, "loop.core_start")) "loop.start"
        else if (std.mem.eql(u8, old, "loop.core_end")) "loop.end"
        else old;
    var buf: [96]u8 = undefined;
    const alias = std.fmt.bufPrint(&buf, "inkling2_loop.{s}", .{new}) catch return null;
    return doc.get(alias);
}

fn metaInt(doc:''')
source = replace(source, 'return (doc.get(key) orelse return error.MissingMetadata).unsigned();', '''const value = try (modelMeta(doc, key) orelse return error.MissingMetadata).unsigned();
    if (std.mem.eql(u8, key, "inkling2.block_count") and doc.get(key) == null) {
        if (value != LAYERS) return error.UnsupportedModel;
        const loops = try metaInt(doc, "inkling2.num_loops");
        const start = try metaInt(doc, "inkling2.loop.core_start");
        const end = try metaInt(doc, "inkling2.loop.core_end");
        if (loops != PASSES or start != CORE0 or end != CORE1) return error.UnsupportedModel;
        return value + (loops - 1) * (end - start);
    }
    return value;''')
source = replace(source, '(doc.get(key) orelse return error.MissingMetadata).float()', '(modelMeta(doc, key) orelse return error.MissingMetadata).float()')
source = replace(source, '''    m.loop_q = try uploadF32(d, try m.t("loop_res_query.weight", .{}));
    m.loop_kv_q = try uploadF32(d, try m.t("loop_kv_res_query.weight", .{}));''', '''    if (m.doc.get("inkling2.block_count") != null) {
        m.loop_q = try uploadF32(d, try m.t("loop_res_query.weight", .{}));
        m.loop_kv_q = try uploadF32(d, try m.t("loop_kv_res_query.weight", .{}));
    } else {
        m.loop_q = try mainlineQuery(d, &m, .{ 0, 3 });
        m.loop_kv_q = try mainlineQuery(d, &m, .{ 1, 2 });
    }''')
runner.write_text(source)

server = Path('tools/xpu/inkling2_serve.py')
source = replace(server.read_text(), '''                return self.reply(200, {"status": "ok"})''', '''                return self.reply(200 if runner.p.poll() is None else 503,
                                  {"status": "ok" if runner.p.poll() is None else "runner exited"})
            if self.path == "/slots":
                return self.reply(200, [{"id": 0, "is_processing": runner.lock.locked()}])''')
source = replace(source, '''            max_new = int(body.get("max_tokens") or body.get("max_completion_tokens") or 16384)''', '''            remaining = args.ctx - len(ids)
            if remaining < 1:
                return self.reply(400, {"error": "Prompt exceeds configured context"})
            max_new = min(remaining, int(body.get("max_tokens") or body.get("max_completion_tokens") or 16384))
            if max_new < 1:
                return self.reply(400, {"error": "max_tokens must be positive"})''')
server.write_text(source)
