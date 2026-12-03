"""Lossless reference-table encoding for verbose retrieval receipts."""
import copy
import hashlib
import json
from pathlib import Path


def digest(receipt):
    raw=json.dumps(receipt,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def pack(receipt):
    result=copy.deepcopy(receipt)
    refs=sorted({tuple(v) for r in result["results"]
                 for arm in r["arms"].values() for v in arm["roster"]})
    indices={v:i for i,v in enumerate(refs)}
    for r in result["results"]:
        for arm in r["arms"].values():
            arm["roster"]=[indices[tuple(v)] for v in arm["roster"]]
    return {"schema":"theseus.compact-retrieval-receipt.v1",
            "canonical_sha256":digest(receipt),"row_refs":[list(v) for v in refs],
            "receipt":result}


def unpack(packed):
    if packed["schema"]!="theseus.compact-retrieval-receipt.v1":
        raise ValueError("unknown receipt encoding")
    result=copy.deepcopy(packed["receipt"])
    refs=packed["row_refs"]
    for r in result["results"]:
        for arm in r["arms"].values():
            if any(type(i) is not int or not 0<=i<len(refs) for i in arm["roster"]):
                raise ValueError("invalid row reference")
            arm["roster"]=[list(refs[i]) for i in arm["roster"]]
    if digest(result)!=packed["canonical_sha256"]:
        raise ValueError("receipt digest mismatch")
    return result


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=["pack","unpack"])
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    original=json.loads(args.source.read_bytes())
    result=pack(original) if args.operation=="pack" else unpack(original)
    if args.operation=="pack":
        assert unpack(result)==original
    args.destination.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")
