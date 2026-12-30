// 违规：未指定舍入模式（默认行为随上下文变，钱可能少一分）
package demo;
public class Refund {
    public void fix( java.math.BigDecimal total ) {
        java.math.BigDecimal r = total.setScale(2);
    }
}
