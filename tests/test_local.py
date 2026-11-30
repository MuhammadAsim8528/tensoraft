from modelbuilder.engine import train,predict,validate
import pytest
def test_real_pipeline(tmp_path):
    out=tmp_path/"model"
    m=train(out,dict(width=32,heads=4,layers=1,epochs=8))
    assert m["initial_hash"]!=m["trained_hash"]
    assert m["test"]["macro_f1"]>=.85
    assert predict(out,"refund invoice")["label"]=="billing"
    (out/"labels.json").write_text("corrupted")
    with pytest.raises(ValueError,match="Checksum"): predict(out,"refund")
def test_architecture_validation():
    with pytest.raises(ValueError): validate(dict(width=31,heads=4,layers=1,epochs=8))
