// 新增违规：4 位小数且未指定舍入 —— 这正是增量门禁该拦住的那类改动
package demo;
public class Tax {
    public void fix( java.math.BigDecimal tax ) {
        java.math.BigDecimal r = tax.setScale(4);
    }
}
