use deed_macros::contract;
use std::collections::BTreeMap;

// 参数是 `BTreeMap<...>`：抽样器射程外（域清单见 fuzz::sampleable）。
// 旧版会把这种函数判成 tested 并 GATE PASS；新版必须判 unproven
// 「参数类型不支持抽样」并 FAIL。
//
// 注意：这个反例以前用的是 `&Path`。`&Path` 进了射程之后它就被"治好"了，
// 于是反例失效——说明反例必须钉在**射程外**的类型上，而不是随便一个复杂类型。
#[contract(ensures = "result >= 0")]
pub fn unsamplable(p: BTreeMap<String, u8>) -> i32 {
    p.len() as i32
}
