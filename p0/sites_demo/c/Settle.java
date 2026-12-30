// 合规：1 位小数，显式舍入
package demo;
public class Settle {
    public void fix( java.math.BigDecimal fee ) {
        java.math.BigDecimal r = fee.setScale(1, java.math.RoundingMode.HALF_UP);
    }
}
