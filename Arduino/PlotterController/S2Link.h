#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if defined(ARDUINO_UNOWIFIR4) || defined(ARDUINO_UNOR4_WIFI)
#include <Arduino.h>
#include <IRQManager.h>
extern "C" {
fsp_err_t HW_SCE_McuSpecificInit(void);
fsp_err_t HW_SCE_RNG_Read(uint32_t *);
}
#endif

class S2Link {
public:
    static constexpr size_t MaxData = 255;

    // 256 bytes at 115200 8N1 take about 22.2 ms on wire.
    static constexpr uint32_t TxTimeoutUs = 80000;
    static constexpr uint32_t TxGateDiagnosticUs = 80000;
    enum class TxFault { None, CompletionTimeout, ZeroWriteTimeout };
    enum class InitStatus { Uninitialized, Ready, Uart, Uid, RandomInit, RandomRead, RandomZero };
    enum class Priority { Reply, Telemetry, Fault, Stop, Sample };

    struct Identity {
        char uid[33] = {};
        char boot[33] = {};
        InitStatus status = InitStatus::Uninitialized;
    };

    struct Port {
        // read: -1 if empty, -2 on a stream discontinuity, or the next byte.
        bool (*begin)(void *);
        bool (*uid)(void *, uint8_t *);
        bool (*randomInit)(void *);
        bool (*randomRead)(void *, uint32_t *);
        int (*read)(void *);
        // Accepted prefix stays owned by the driver until complete() returns true.
        size_t (*write)(void *, const uint8_t *, size_t);
        bool (*complete)(void *);
        bool (*interruptsEnabled)(void *);
        void *context;
    };

    struct TxGate {
        bool interruptsEnabled;
        bool starting;
        bool poweredOrPulse;
    };

    struct ServiceStats {
        uint32_t calls = 0;
        uint32_t lastGapUs = 0;
        uint32_t maxGapUs = 0;
        uint32_t zeroWrites = 0;
        uint32_t prolongedTxGateClosures = 0;
    };

    using RxFaultHook = void (*)(void *, uint32_t nowUs);
    using ServiceHook = void (*)(void *, uint32_t nowUs);

    explicit S2Link(Port port) : port_(port) {}
    S2Link(const S2Link &) = delete;
    S2Link &operator=(const S2Link &) = delete;

    InitStatus init() {
        if (identity_.status != InitStatus::Uninitialized) return identity_.status;
        uartReady_ = port_.begin(port_.context);
        if (!uartReady_) return identity_.status = InitStatus::Uart;
        uint8_t uid[16] = {};
        if (!port_.uid(port_.context, uid)) return identity_.status = InitStatus::Uid;
        encode(uid, identity_.uid);
        uint32_t words[4] = {};
        if (!port_.randomInit(port_.context)) return identity_.status = InitStatus::RandomInit;
        if (!port_.randomRead(port_.context, words)) return identity_.status = InitStatus::RandomRead;
        if (!(words[0] | words[1] | words[2] | words[3])) {
            return identity_.status = InitStatus::RandomZero;
        }
        uint8_t bytes[16];
        for (size_t i = 0; i < sizeof(bytes); ++i) {
            bytes[i] = static_cast<uint8_t>(words[i / 4] >> (24 - 8 * (i % 4)));
        }
        encode(bytes, identity_.boot);
        return identity_.status = InitStatus::Ready;
    }

    const Identity &identity() const { return identity_; }
    bool motionAllowed() const { return identity_.status == InitStatus::Ready && !linkFault(); }
    TxFault txFault() const { return txFault_; }
    bool linkFault() const { return rxFault_ || txFault_ != TxFault::None; }
    bool rxDiscontinuity() const { return rxFault_; }

    // Acknowledge only after stopping outputs, clearing plans and invalidating the session.
    // This releases the RX interlock. The caller must require fresh authorization.
    void acknowledgeRxFault() { rxFault_ = false; }
    const ServiceStats &serviceStats() const { return stats_; }

    // Dequeues a complete command after service(). Each observed STOP takes priority
    // and invalidates earlier queued commands. Output needs MaxData + 1 bytes.
    bool rxPoll(char (&out)[MaxData + 1]) {
        if (rxFault_) return false;
        if (stopCount_) {
            --stopCount_;
            memcpy(out, "STOP", 5);
            return true;
        }
        if (txFault_ != TxFault::None || !rxCount_) return false;
        memcpy(out, rx_[rxHead_], strlen(rx_[rxHead_]) + 1);
        rxHead_ = (rxHead_ + 1) % RxSlots;
        --rxCount_;
        return true;
    }

    // Enqueue one LF-free frame. A rejected critical reply requires caller shutdown.
    bool tryTx(const char *line, Priority priority = Priority::Reply) {
        if (!uartReady_ || txFault_ != TxFault::None) return false;
        size_t length = 0;
        while (length <= MaxData && line[length]) {
            const auto byte = static_cast<uint8_t>(line[length++]);
            if (byte < 0x20 || byte > 0x7e) return false;
        }
        if (!length || length > MaxData) return false;
        size_t slot = static_cast<size_t>(priority);
        if (priority == Priority::Reply && tx_[0].length) slot = 5;
        Frame &frame = tx_[slot];
        if (frame.length && priority != Priority::Telemetry) return false;
        memcpy(frame.bytes, line, length);
        frame.bytes[length] = '\n';
        frame.length = length + 1;
        frame.order = nextOrder_++;
        return true;
    }

    void discardTelemetry() {
        tx_[static_cast<size_t>(Priority::Telemetry)].length = 0;
        if (txFault_ == TxFault::None && !offset_ && !inFlight_ && activePriority_ == Priority::Telemetry) {
            active_.length = 0;
        }
    }

    bool txDone() const { return txFault_ == TxFault::None && !active_.length && !inFlight_; }
    bool isIdle() const {
        if (!txDone() || lineError_) return false;
        for (const auto &frame : tx_) {
            if (frame.length) return false;
        }
        return true;
    }

    // nowUs is uint32 monotonic microseconds, with natural wrap. Call in foreground.
    // The optional control hook runs before bounded RX and TX work.
    // The existing fault hook runs synchronously on RX discontinuity or a latched TX fault.
    void service(uint32_t nowUs, TxGate gate, ServiceHook hook = nullptr,
                 void *context = nullptr, RxFaultHook rxFaultHook = nullptr) {
        if (haveTime_) {
            stats_.lastGapUs = nowUs - lastUs_;
            if (stats_.lastGapUs > stats_.maxGapUs) stats_.maxGapUs = stats_.lastGapUs;
        }
        haveTime_ = true;
        lastUs_ = nowUs;
        ++stats_.calls;
        if (hook) hook(context, nowUs);
        if (!uartReady_) return;

        // Check the deadline even if RX errors repeatedly interrupt service.
        if (inFlight_ && nowUs - txStartUs_ >= TxTimeoutUs) {
            if (port_.complete(port_.context)) finishWrite();
            else {
                latchTxFault(TxFault::CompletionTimeout);
                if (rxFaultHook) rxFaultHook(context, nowUs);
                return;
            }
        }

        for (size_t i = 0; i < 64; ++i) {
            const int byte = port_.read(port_.context);
            if (byte == -1) break;
            if (byte == -2) {
                rxFault_ = true;
                rxCount_ = 0;
                rxLength_ = 0;
                badLine_ = false;
                trailingCr_ = false;
                lineError_ = nullptr;
                resyncRx_ = true;
                discardTelemetry();
                if (rxFaultHook) rxFaultHook(context, nowUs);
                return;
            }
            if (resyncRx_) {
                // A suffix after a gap cannot be interpreted as a command.
                if (byte == '\n') resyncRx_ = false;
            } else if (!rxFault_) {
                receive(byte);
            }
        }
        if (inFlight_ && port_.complete(port_.context)) finishWrite();
        if (txFault_ != TxFault::None || inFlight_) return;
        if (!gate.interruptsEnabled || gate.starting || gate.poweredOrPulse ||
            !port_.interruptsEnabled(port_.context)) {
            trackClosedGate(nowUs);
            return;
        }
        trackingGate_ = reportedGate_ = false;

        if (lineError_ && tryTx(lineError_, Priority::Reply)) lineError_ = nullptr;
        const size_t slot = nextSlot();
        if (!active_.length) {
            if (slot == TxSlots) {
                trackingZero_ = false;
                return;
            }
            // Copy the selected slot to stable driver storage. Lock it
            // only on acceptance, so zero writes cannot block urgent preemption.
            active_ = tx_[slot];
            offset_ = 0;
            activePriority_ = slot == 5 ? Priority::Reply : static_cast<Priority>(slot);
            startWrite();
            if (inFlight_) tx_[slot].length = 0;
            else active_.length = 0;
        } else {
            startWrite();
        }
        if (txFault_ != TxFault::None && rxFaultHook) rxFaultHook(context, nowUs);
    }

private:
    static constexpr size_t RxSlots = 2;
    static constexpr size_t TxSlots = 6;
    struct Frame {
        uint8_t bytes[MaxData + 1] = {};
        size_t length = 0;
        uint32_t order = 0;
    };

    static void encode(const uint8_t *source, char *target) {
        for (size_t i = 0; i < 16; ++i) {
            target[i * 2] = "0123456789ABCDEF"[source[i] >> 4];
            target[i * 2 + 1] = "0123456789ABCDEF"[source[i] & 15];
        }
        target[32] = '\0';
    }

    void receive(int byte) {
        if (byte == '\n') {
            if (badLine_ || !rxLength_) {
                lineError_ = "ERR,LINE,ARG";
            } else {
                input_[rxLength_] = '\0';
                if (strcmp(input_, "STOP") == 0) {
                    if (stopCount_ != UINT32_MAX) ++stopCount_;
                    rxCount_ = 0;
                } else if (rxCount_ < RxSlots) {
                    const size_t slot = (rxHead_ + rxCount_) % RxSlots;
                    memcpy(rx_[slot], input_, rxLength_ + 1);
                    ++rxCount_;
                } else {
                    lineError_ = "ERR,LINE,BUSY";
                }
            }
            rxLength_ = 0;
            badLine_ = false;
            trailingCr_ = false;
        } else if (!badLine_) {
            if (trailingCr_) badLine_ = true;
            else if (byte == '\r') trailingCr_ = true;
            else if (byte < 0x20 || byte > 0x7e || rxLength_ == MaxData) badLine_ = true;
            else input_[rxLength_++] = static_cast<char>(byte);
        }
    }

    size_t nextSlot() const {
        // Dedicated urgent slots 2–4, normal replies 0/5, replaceable telemetry 1.
        size_t best = TxSlots;
        unsigned rank = 3;
        for (size_t i = 0; i < TxSlots; ++i) {
            if (!tx_[i].length) continue;
            const unsigned candidate = i == 1 ? 2 : (i == 0 || i == 5 ? 1 : 0);
            if (candidate < rank ||
                (candidate == rank && nextOrder_ - tx_[i].order > nextOrder_ - tx_[best].order)) {
                rank = candidate;
                best = i;
            }
        }
        return best;
    }

    void finishWrite() {
        inFlight_ = false;
        if (offset_ == active_.length) active_.length = 0;
    }

    void latchTxFault(TxFault fault) {
        txFault_ = fault;
        // FSP may still own active_.bytes. Freeze the buffer until reset.
        inFlight_ = false;
        rxCount_ = 0;
        for (auto &frame : tx_) frame.length = 0;
    }

    void trackClosedGate(uint32_t nowUs) {
        bool pending = active_.length || lineError_;
        for (const auto &frame : tx_) pending |= frame.length != 0;
        if (!pending) {
            trackingGate_ = reportedGate_ = false;
        } else if (!trackingGate_) {
            trackingGate_ = true;
            gateSinceUs_ = nowUs;
        } else if (!reportedGate_ && nowUs - gateSinceUs_ >= TxGateDiagnosticUs) {
            reportedGate_ = true;
            ++stats_.prolongedTxGateClosures;
        }
    }

    void startWrite() {
        const size_t remaining = active_.length - offset_;
        const size_t accepted = port_.write(port_.context, active_.bytes + offset_, remaining);
        if (accepted && accepted <= remaining) {
            offset_ += accepted;
            inFlight_ = true;
            txStartUs_ = lastUs_;
            trackingZero_ = false;
        } else {
            ++stats_.zeroWrites;
            if (!trackingZero_) {
                trackingZero_ = true;
                zeroSinceUs_ = lastUs_;
            } else if (lastUs_ - zeroSinceUs_ >= TxTimeoutUs) {
                latchTxFault(TxFault::ZeroWriteTimeout);
            }
        }
    }

    Port port_;
    Identity identity_;
    ServiceStats stats_;
    bool uartReady_ = false;
    bool haveTime_ = false;
    uint32_t lastUs_ = 0;
    char input_[MaxData + 1] = {};
    size_t rxLength_ = 0;
    bool badLine_ = false;
    bool trailingCr_ = false;
    bool rxFault_ = false;
    bool resyncRx_ = false;
    char rx_[RxSlots][MaxData + 1] = {};
    size_t rxHead_ = 0;
    size_t rxCount_ = 0;
    uint32_t stopCount_ = 0;
    const char *lineError_ = nullptr;
    Frame tx_[TxSlots];
    Frame active_;
    Priority activePriority_ = Priority::Reply;
    size_t offset_ = 0;
    bool inFlight_ = false;
    uint32_t txStartUs_ = 0;
    uint32_t zeroSinceUs_ = 0;
    uint32_t gateSinceUs_ = 0;
    TxFault txFault_ = TxFault::None;
    bool trackingZero_ = false;
    bool trackingGate_ = false;
    bool reportedGate_ = false;
    uint32_t nextOrder_ = 0;
};


class S2UartBuffer {
public:
    void receive(uint8_t byte) {
        const uint16_t next = (head_ + 1) % RingSize;
        if (next == tail_) {
            receiveError();
        } else {
            ring_[head_] = byte;
            head_ = next;
        }
    }

    static constexpr uint32_t RxErrorMask = 0x78; // FSP r_uart_api.h
    bool receiveEventError(uint32_t events) {
        if (!(events & RxErrorMask)) return false;
        receiveError();
        return true;
    }
    void receiveError() { rxLost_ = true; }
    void startTransmit() { done_ = false; }
    void transmitComplete() { done_ = true; }
    bool complete() const { return done_; }

    // Foreground only. RXI and ERI share producer state. TX completion
    // has its own flag and can run throughout the read.
    template <typename Interrupts, typename Vector>
    int read(Interrupts &irq, Vector rxi, Vector eri) {
        const bool restoreRx = irq.enabled(rxi);
        const bool restoreError = irq.enabled(eri);
        irq.disable(rxi);
        irq.disable(eri);
        int result = -1;
        if (rxLost_) {
            rxLost_ = false;
            tail_ = head_;
            result = -2;
        } else if (head_ != tail_) {
            result = ring_[tail_];
            tail_ = (tail_ + 1) % RingSize;
        }
        irq.publish();
        if (restoreRx) irq.enable(rxi);
        if (restoreError) irq.enable(eri);
        return result;
    }

private:
    static constexpr size_t RingSize = 512;
    volatile bool done_ = false;
    volatile bool rxLost_ = false;
    volatile uint16_t head_ = 0;
    volatile uint16_t tail_ = 0;
    volatile uint8_t ring_[RingSize] = {};
};

#if defined(ARDUINO_UNOWIFIR4) || defined(ARDUINO_UNOR4_WIFI)
class S2UnoPort {
public:
    S2UnoPort() = default;
    S2UnoPort(const S2UnoPort &) = delete;
    S2UnoPort &operator=(const S2UnoPort &) = delete;

    S2Link::Port interface() {
        return {begin, uid, randomInit, randomRead, read, write, complete, interruptsEnabled, this};
    }

private:
    static bool begin(void *context) {
        auto &self = *static_cast<S2UnoPort *>(context);
        // Core 1.6.0 UNO R4 WiFi builds with NO_USB. main() leaves the bridge
        // UART unopened. Sketch and libraries must leave Serial/_UART1_ unused.
        static S2UnoPort *owner = nullptr;
        if (owner || !interruptsEnabled(context)) return false;
        const auto tx = getPinCfgs(UART1_TX_PIN, PIN_CFG_REQ_UART_TX);
        const auto rx = getPinCfgs(UART1_RX_PIN, PIN_CFG_REQ_UART_RX);
        if (tx.empty() || rx.empty() || !tx[0] || !rx[0] ||
            GET_CHANNEL(tx[0]) != GET_CHANNEL(rx[0])) return false;

        auto &cfg = self.cfg_;
        cfg.channel = GET_CHANNEL(tx[0]);
        if (cfg.channel >= MAX_UARTS || UART::g_uarts[cfg.channel]) return false;
        const auto function = USE_SCI_EVEN_CFG(tx[0]) ? IOPORT_PERIPHERAL_SCI0_2_4_6_8 :
                                                        IOPORT_PERIPHERAL_SCI1_3_5_7_9;
        if (R_IOPORT_PinCfg(&g_ioport_ctrl, g_pin_cfg[UART1_TX_PIN].pin,
                            IOPORT_CFG_PERIPHERAL_PIN | function) != FSP_SUCCESS ||
            R_IOPORT_PinCfg(&g_ioport_ctrl, g_pin_cfg[UART1_RX_PIN].pin,
                            IOPORT_CFG_PERIPHERAL_PIN | function) != FSP_SUCCESS) return false;
        if (R_SCI_UART_BaudCalculate(115200, true, 3000, &self.baud_) != FSP_SUCCESS) return false;

        self.ext_.clock = SCI_UART_CLOCK_INT;
        self.ext_.rx_edge_start = SCI_UART_START_BIT_FALLING_EDGE;
        self.ext_.rx_fifo_trigger = SCI_UART_RX_FIFO_TRIGGER_MAX;
        self.ext_.flow_control = SCI_UART_FLOW_CONTROL_RTS;
        self.ext_.flow_control_pin = static_cast<bsp_io_port_pin_t>(UINT16_MAX);
        self.ext_.p_baud_setting = &self.baud_;
        cfg.data_bits = UART_DATA_BITS_8;
        cfg.parity = UART_PARITY_OFF;
        cfg.stop_bits = UART_STOP_BITS_1;
        cfg.txi_irq = cfg.tei_irq = cfg.rxi_irq = cfg.eri_irq = FSP_INVALID_VECTOR;
        cfg.p_callback = callback;
        cfg.p_context = &self;
        cfg.p_extend = &self.ext_;
        owner = &self;
        if (IRQManager::getInstance().addPeripheral(IRQ_SCI_UART, &cfg) &&
            R_SCI_UART_Open(&self.ctrl_, &cfg) == FSP_SUCCESS) return true;
        return false;
    }

    static bool uid(void *, uint8_t *bytes) {
        const auto *id = R_BSP_UniqueIdGet();
        if (!id) return false;
        memcpy(bytes, id->unique_id_bytes, 16);
        return true;
    }

    static bool randomInit(void *) { return HW_SCE_McuSpecificInit() == FSP_SUCCESS; }
    static bool randomRead(void *, uint32_t *words) { return HW_SCE_RNG_Read(words) == FSP_SUCCESS; }

    static bool interruptsEnabled(void *) {
        return !__get_PRIMASK() && !__get_BASEPRI() && !__get_FAULTMASK() && !__get_IPSR();
    }

    static void callback(uart_callback_args_t *args) {
        auto &self = *static_cast<S2UnoPort *>(const_cast<void *>(args->p_context));
        static_assert(S2UartBuffer::RxErrorMask ==
                      (UART_EVENT_ERR_PARITY | UART_EVENT_ERR_FRAMING |
                       UART_EVENT_ERR_OVERFLOW | UART_EVENT_BREAK_DETECT),
                      "FSP RX error bits changed");
        if (self.buffer_.receiveEventError(args->event)) return;
        switch (args->event) {
        case UART_EVENT_TX_COMPLETE:
            self.buffer_.transmitComplete();
            break;
        case UART_EVENT_RX_CHAR:
            self.buffer_.receive(static_cast<uint8_t>(args->data));
            break;
        default:
            break;
        }
    }

    struct RxInterrupts {
        bool enabled(IRQn_Type irq) { return NVIC_GetEnableIRQ(irq) != 0; }
        // CMSIS DisableIRQ executes DSB and ISB. Pending requests stay intact.
        void disable(IRQn_Type irq) { NVIC_DisableIRQ(irq); }
        void publish() { __DMB(); }
        void enable(IRQn_Type irq) { NVIC_EnableIRQ(irq); }
    };

    static int read(void *context) {
        auto &self = *static_cast<S2UnoPort *>(context);
        RxInterrupts irq;
        return self.buffer_.read(irq, self.cfg_.rxi_irq, self.cfg_.eri_irq);
    }

    static size_t write(void *context, const uint8_t *data, size_t count) {
        auto &self = *static_cast<S2UnoPort *>(context);
        self.buffer_.startTransmit();
        return R_SCI_UART_Write(&self.ctrl_, data, count) == FSP_SUCCESS ? count : 0;
    }

    static bool complete(void *context) { return static_cast<S2UnoPort *>(context)->buffer_.complete(); }

    sci_uart_instance_ctrl_t ctrl_ = {};
    uart_cfg_t cfg_ = {};
    sci_uart_extended_cfg_t ext_ = {};
    baud_setting_t baud_ = {};
    S2UartBuffer buffer_;
};

#endif
