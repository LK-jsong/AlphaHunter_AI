from app.case_engine.similarity import weighted_cosine, compare_case

CONFIG={
    "features":[
        {"code":"a","group":"market","weight":1},
        {"code":"b","group":"event","weight":1},
        {"code":"c","group":"financial","weight":1},
    ],
    "group_weights":{"market":0.35,"event":0.40,"financial":0.25}
}

def test_identical_vectors_high_similarity():
    result=compare_case(
        {"a":1,"b":1,"c":1},
        {"a":1,"b":1,"c":1},
        CONFIG,
        {"case_id":1,"case_name":"X","ticker":"ABC","anchor_date":"2026-01-01"}
    )
    assert result.total_similarity==100.0

def test_sparse_overlap_penalty():
    full=compare_case(
        {"a":1,"b":1,"c":1},
        {"a":1,"b":1,"c":1},
        CONFIG,
        {"case_id":1,"case_name":"X","ticker":"ABC","anchor_date":"2026-01-01"}
    )
    sparse=compare_case(
        {"a":1,"b":1,"c":1},
        {"a":1,"b":None,"c":None},
        CONFIG,
        {"case_id":1,"case_name":"X","ticker":"ABC","anchor_date":"2026-01-01"}
    )
    assert sparse.total_similarity < full.total_similarity

def test_opposite_event_reduces_similarity():
    similar=compare_case(
        {"a":0.2,"b":1,"c":0.3},
        {"a":0.2,"b":1,"c":0.3},
        CONFIG,
        {"case_id":1,"case_name":"X","ticker":"ABC","anchor_date":"2026-01-01"}
    )
    opposite=compare_case(
        {"a":0.2,"b":1,"c":0.3},
        {"a":0.2,"b":-1,"c":0.3},
        CONFIG,
        {"case_id":2,"case_name":"Y","ticker":"XYZ","anchor_date":"2026-01-01"}
    )
    assert opposite.total_similarity < similar.total_similarity
