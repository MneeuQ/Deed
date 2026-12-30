// 合规：显式指定舍入模式，且小数位 2 位
package demo;
public class Order {
    public void fix( java.math.BigDecimal total ) {
        java.math.BigDecimal r = total.setScale(2, java.math.RoundingMode.HALF_UP);
    }
}
