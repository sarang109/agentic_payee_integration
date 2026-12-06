// SPDX-License-Identifier: Apache-2.0
//
// Compile check: see the "Compile check" note at the end of this header; it is updated by hand after each check.
//
// RefundableEscrow (Paper 2, MERIDIAN-R): one payment held in escrow so that a diversion can still be undone.
//
//   - The payer deposits `amount` of an ERC-20 token (USDC-style: transfer and transferFrom return a bool, or
//     nothing). The payer must first approve this contract for `amount`.
//   - Once block.timestamp >= releaseAfter, ANYONE can trigger the release; the funds always go to the payee, who is
//     fixed at deployment. The caller gains nothing, and a payee that cannot send a transaction (a lost key, a
//     contract without the call) cannot strand the funds.
//   - The designated verifier can refund the funds to the payer while block.timestamp < releaseAfter and the
//     funds have not been released. At and after releaseAfter nobody can refund, so exactly one of release and
//     refund is possible at any time.
//   - Every transition emits an event. There is no owner, no admin, no upgrade path, no way to change the
//     parties, the amount or the release time after deployment, and no function that moves funds other than
//     release and refund.
//   - State is updated before the token is called (checks-effects-interactions), so a token that calls back
//     finds the escrow already settled.
//
// One deployment holds one payment. The verifier is trusted only to refund early: it can never move funds to
// itself, only back to the payer.
//
// Network: written for Base Sepolia (chain id 84532) test use only. This file has never been deployed.
//
// Compile check: compiled with solcjs 0.8.39 (npm package solc 0.8.39) in a temporary directory outside the
// repository; the result is recorded in contracts/RefundableEscrow.compile.json next to this file.

pragma solidity ^0.8.20;

interface IERC20 {
    function transfer(address to, uint256 value) external returns (bool);
    function transferFrom(address from, address to, uint256 value) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

contract RefundableEscrow {
    enum State { Created, Funded, Released, Refunded }

    IERC20 public immutable token;
    address public immutable payer;
    address public immutable payee;
    address public immutable verifier;
    uint256 public immutable amount;
    uint64 public immutable releaseAfter;

    State public state;

    event Deposited(address indexed payer, uint256 amount);
    event Released(address indexed payee, uint256 amount);
    event Refunded(address indexed payer, address indexed verifier, uint256 amount);

    error InvalidParameters();
    error NotPayer();
    error NotVerifier();
    error WrongState(State current);
    error TooEarly(uint256 releaseAfter, uint256 nowTs);
    error TooLate(uint256 releaseAfter, uint256 nowTs);
    error TokenTransferFailed();

    constructor(IERC20 token_, address payer_, address payee_, address verifier_, uint256 amount_,
                uint64 releaseAfter_) {
        if (address(token_) == address(0) || payer_ == address(0) || payee_ == address(0)
            || verifier_ == address(0) || amount_ == 0 || releaseAfter_ <= block.timestamp
            || payee_ == verifier_ || payer_ == payee_) {
            revert InvalidParameters();
        }
        token = token_;
        payer = payer_;
        payee = payee_;
        verifier = verifier_;
        amount = amount_;
        releaseAfter = releaseAfter_;
    }

    /// The payer funds the escrow once.
    function deposit() external {
        if (msg.sender != payer) revert NotPayer();
        if (state != State.Created) revert WrongState(state);
        state = State.Funded;
        uint256 before = token.balanceOf(address(this));
        _safeTransferFrom(payer, address(this), amount);
        if (token.balanceOf(address(this)) - before != amount) revert TokenTransferFailed();
        emit Deposited(payer, amount);
    }

    /// Anyone may trigger the release once the release time has come; the funds go to the payee.
    function release() external {
        if (state != State.Funded) revert WrongState(state);
        if (block.timestamp < releaseAfter) revert TooEarly(releaseAfter, block.timestamp);
        state = State.Released;
        emit Released(payee, amount);
        _safeTransfer(payee, amount);
    }

    /// The verifier returns the funds to the payer before the release time.
    function refund() external {
        if (msg.sender != verifier) revert NotVerifier();
        if (state != State.Funded) revert WrongState(state);
        if (block.timestamp >= releaseAfter) revert TooLate(releaseAfter, block.timestamp);
        state = State.Refunded;
        emit Refunded(payer, verifier, amount);
        _safeTransfer(payer, amount);
    }

    function _safeTransfer(address to, uint256 value) private {
        (bool ok, bytes memory ret) = address(token).call(abi.encodeCall(IERC20.transfer, (to, value)));
        if (!ok || (ret.length != 0 && !abi.decode(ret, (bool)))) revert TokenTransferFailed();
    }

    function _safeTransferFrom(address from, address to, uint256 value) private {
        (bool ok, bytes memory ret) = address(token).call(abi.encodeCall(IERC20.transferFrom, (from, to, value)));
        if (!ok || (ret.length != 0 && !abi.decode(ret, (bool)))) revert TokenTransferFailed();
    }
}
