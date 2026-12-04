"""Validate the dataset parser before sharing it with the cloud."""
import csv
import pytest
from modelbuilder.datasets import prepare

def sample():
    return "text,label\n"+"\n".join(f"{topic} {word},{label}" for label,topic in (("billing","invoice"),("shipping","parcel")) for word in "red blue green orange yellow violet brown black white silver gold pink".split())

def test_deterministic_split_and_digest():
    text=sample()
    a,raw,digest=prepare(text)
    b,raw2,digest2=prepare(text)
    assert raw==raw2 and digest==digest2
    assert a["counts"]==[16,4,4]
    sets=[{t for t,_ in rows} for rows in a["splits"]]
    assert all(not sets[i]&sets[j] for i in range(3) for j in range(i))
    assert prepare(text.replace("invoice red","invoice amber"))[2]!=digest

@pytest.mark.parametrize("bad",["text,wrong\nx,y","text,label\nfoo,a","text,label\nfoo,a\nFOO,b"],ids=["wrong-header","insufficient","conflicting"])
def test_invalid_dataset_rejected(bad):
    with pytest.raises((ValueError,csv.Error)):prepare(bad)

def test_oversized_dataset():
    with pytest.raises(ValueError):prepare("text,label\n"+("x"*1000001)+",a")
