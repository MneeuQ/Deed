package demo.dao;

public class OrderDao {
    // 真正去库里捞的时候取了 100 条——和接口承诺的 20 不是一回事
    public static final int limit = 100;
}
