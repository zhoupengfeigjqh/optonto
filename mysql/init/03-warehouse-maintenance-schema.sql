-- 立库设备维护信息管理库（依据本体「立库 / 设备维护」v1.0 的 7 个概念与 9 条对象关系）
-- 说明：
--   1. 表与列按本体概念、属性一一映射；NOT NULL / UNIQUE 对应本体 required / unique 约束。
--   2. 关系通过同名列表达（与现有 onto_material 风格一致），仅建索引，暂不建外键 / CHECK / 额外唯一约束。
CREATE DATABASE IF NOT EXISTS onto_warehouse_maintenance
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE onto_warehouse_maintenance;

-- 设备（Device）
CREATE TABLE IF NOT EXISTS device (
    id          BIGINT      AUTO_INCREMENT PRIMARY KEY,
    device_id   VARCHAR(32) NOT NULL COMMENT '设备编号',
    device_type VARCHAR(16) NOT NULL COMMENT '设备类型（堆垛机/输送机）',
    status      VARCHAR(16) NOT NULL COMMENT '设备状态（停机/运行/维护）',
    created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_device_id (device_id),
    KEY idx_device_type (device_type),
    KEY idx_device_status (status)
) ENGINE=InnoDB COMMENT='设备';

-- 部件（Component），归属设备：device.device_id 1:N component.device_id
CREATE TABLE IF NOT EXISTS component (
    id             BIGINT      AUTO_INCREMENT PRIMARY KEY,
    component_id   VARCHAR(32) NOT NULL COMMENT '部件编号',
    component_type VARCHAR(32) NOT NULL COMMENT '部件类型',
    device_id      VARCHAR(32) NOT NULL COMMENT '所属设备编号',
    created_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_component_id (component_id),
    KEY idx_component_device_id (device_id),
    KEY idx_component_type (component_type)
) ENGINE=InnoDB COMMENT='部件';

-- 传感器（Sensor），安装于部件：component.component_id 1:N sensor.install_component_id
CREATE TABLE IF NOT EXISTS sensor (
    id                  BIGINT      AUTO_INCREMENT PRIMARY KEY,
    sensor_id           VARCHAR(32) NOT NULL COMMENT '传感器编号',
    sensor_type         VARCHAR(16) NOT NULL COMMENT '传感器类型（振动/电流/压力/温度/编码器）',
    install_component_id VARCHAR(32) NOT NULL COMMENT '安装部件编号',
    created_at          DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at          DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_sensor_id (sensor_id),
    KEY idx_sensor_install_component_id (install_component_id),
    KEY idx_sensor_type (sensor_type)
) ENGINE=InnoDB COMMENT='传感器';

-- 参数（Parameter），由传感器产生：sensor.sensor_id 1:N parameter.sensor_id
CREATE TABLE IF NOT EXISTS parameter (
    id                 BIGINT        AUTO_INCREMENT PRIMARY KEY,
    parameter_id       VARCHAR(32)   NOT NULL COMMENT '参数编号（参数项+工况唯一标识）',
    parameter_name     VARCHAR(64)   NOT NULL COMMENT '参数名称',
    sensor_id          VARCHAR(32)   NOT NULL COMMENT '所属传感器编号',
    current_value      DECIMAL(12,4) NOT NULL COMMENT '当前值',
    normal_lower_limit DECIMAL(12,4) NOT NULL COMMENT '正常下限',
    normal_upper_limit DECIMAL(12,4) NOT NULL COMMENT '正常上限',
    condition_tag      VARCHAR(16)   NOT NULL COMMENT '工况标签（满载/空载/伸出/缩回）',
    unit               VARCHAR(32)   NOT NULL COMMENT '单位',
    created_at         DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at         DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_parameter_id (parameter_id),
    KEY idx_parameter_sensor_id (sensor_id),
    KEY idx_parameter_name (parameter_name),
    KEY idx_parameter_condition_tag (condition_tag)
) ENGINE=InnoDB COMMENT='参数';

-- 故障现象（FaultPhenomenon），归属部件：component.component_id 1:N fault_phenomenon.component_id
-- 触发参数：fault_phenomenon.trigger_parameter_id N:1 parameter.parameter_id
CREATE TABLE IF NOT EXISTS fault_phenomenon (
    id                   BIGINT      AUTO_INCREMENT PRIMARY KEY,
    phenomenon_code      VARCHAR(32) NOT NULL COMMENT '现象编码',
    phenomenon_name      VARCHAR(64) NOT NULL COMMENT '现象名称',
    component_id         VARCHAR(32) NOT NULL COMMENT '所属部件编号',
    trigger_parameter_id VARCHAR(32) NOT NULL COMMENT '触发参数编号',
    created_at           DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at           DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_phenomenon_code (phenomenon_code),
    KEY idx_fp_component_id (component_id),
    KEY idx_fp_trigger_parameter_id (trigger_parameter_id)
) ENGINE=InnoDB COMMENT='故障现象';

-- 故障原因（FaultCause），归属现象：fault_phenomenon.phenomenon_code 1:N fault_cause.phenomenon_code
CREATE TABLE IF NOT EXISTS fault_cause (
    id                  BIGINT       AUTO_INCREMENT PRIMARY KEY,
    cause_code          VARCHAR(32)  NOT NULL COMMENT '原因编码',
    cause_name          VARCHAR(64)  NOT NULL COMMENT '原因名称',
    recommended_measure VARCHAR(512) NOT NULL COMMENT '推荐维修措施',
    phenomenon_code     VARCHAR(32)  NOT NULL COMMENT '所属现象编码',
    created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_cause_code (cause_code),
    KEY idx_fc_phenomenon_code (phenomenon_code)
) ENGINE=InnoDB COMMENT='故障原因';

-- 故障事件（FaultEvent），关联设备 / 故障现象 / 故障原因
CREATE TABLE IF NOT EXISTS fault_event (
    id              BIGINT      AUTO_INCREMENT PRIMARY KEY,
    event_id        VARCHAR(32) NOT NULL COMMENT '事件编号',
    occurred_at     DATETIME    NOT NULL COMMENT '发生时间',
    device_id       VARCHAR(32) NOT NULL COMMENT '设备编号',
    phenomenon_code VARCHAR(32) NOT NULL COMMENT '故障现象编码',
    cause_code      VARCHAR(32) NOT NULL COMMENT '故障原因编码',
    created_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at      DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    UNIQUE KEY uk_event_id (event_id),
    KEY idx_fe_device_id (device_id),
    KEY idx_fe_phenomenon_code (phenomenon_code),
    KEY idx_fe_cause_code (cause_code),
    KEY idx_fe_occurred_at (occurred_at)
) ENGINE=InnoDB COMMENT='故障事件';
