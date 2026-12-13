"""以压缩包的 SHA-256 核对保留画面和音轨。"""
import json
from media import binary, run, write, read


def packets(path, indices):
    raw = run([binary("ffprobe"), "-v", "error", "-show_packets",
               "-show_data_hash", "sha256", "-show_entries",
               "packet=stream_index,pts_time,dts_time,duration_time,flags,data_hash:packet_side_data=",
               "-of", "json", path]).stdout
    tracks = {idx: [] for idx in indices}
    for p in json.loads(raw)["packets"]:
        if p["stream_index"] not in tracks:
            continue
        tracks[p["stream_index"]].append([float(p["pts_time"]), float(p["dts_time"]),
                                         float(p.get("duration_time", 0)), "K" in p["flags"],
                                         p["data_hash"].split(":")[-1]])
    return list(tracks.values())


def source_tracks(job, meta):
    index = job / "packet-index.json"
    if not index.exists():
        tracks = packets(meta["path"], [s["index"] for s in [meta["video"], *meta["audio"]]])
        write(index, json.dumps({"sha256": meta["fingerprint"]["sha256"], "tracks": tracks},
                                separators=(",", ":")))
    data = read(index)
    if data["sha256"] != meta["fingerprint"]["sha256"]:
        raise ValueError("包索引与原片不符")
    return data["tracks"]
